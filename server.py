"""运行：python server.py [--port 8765] [--db database/bytime.sqlite3]"""
from argparse import ArgumentParser
from contextlib import closing
from datetime import date, timedelta
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address
import hashlib
import json
import mimetypes
import os
from pathlib import Path
import re
import sys
from shutil import copyfileobj
from tempfile import SpooledTemporaryFile
from urllib.parse import parse_qs, quote, unquote, urlsplit

from backend import bench_feedback, body_heatmap, canteen, diary_guard, diary_sync, meal_changes, meal_plans
from backend import fitnessmedia
from backend.coach import reply, weekly
from backend.formulas import parse_meal
from backend.store import Store, Missing, FOODS, DISH_REFERENCES, day
from backend import daily_tasks, local_agenda, companion, meal_preview, metric_changes, recipe_text
from backend import journal, mealmedia, performance, workout_import, workout_sets
from backend import diet_patterns, next_meal, next_training, training_plan_model, training_planner
from backend import training_chat, training_chat_model

ROOT=Path(__file__).resolve().parent
WEB=(ROOT/"frontend").resolve()
CACHE=ROOT/".cache"


def review_landmarker():
    """Serve only the pinned public model, or the bundled Lite model offline."""
    directory = ROOT / 'pose-data' if getattr(sys, 'frozen', False) else CACHE / 'desktop-build/media'
    full = directory / 'pose_landmarker_full.task'
    try:
        if full.resolve(strict=True) == full and full.is_file() and full.stat().st_size == 9398198:
            with full.open('rb') as file:
                data = file.read(9398199)
            if hashlib.sha256(data).hexdigest() == '5134a3aad27a58b93da0088d431f366da362b44e3ccfbe3462b3827a839011b1':
                return data
    except (OSError, RuntimeError):
        pass
    return (WEB / 'vendor/pose/pose_landmarker_lite.task').read_bytes()


def forwarded_request(headers):
    return any(key in headers for key in ("Forwarded","X-Forwarded-For","X-Forwarded-Host"))


class Problem(Exception):
    def __init__(self,status,message):
        self.status,self.message=status,message


def query_integer(value, label):
    # int() includes invalid input in its exception, sometimes including pasted personal data.
    if not isinstance(value,str) or not re.fullmatch(r"[0-9]{1,15}",value):
        raise Problem(400,label+"格式有误。")
    return int(value)


def workout_form(store,db,uid,data,*,receipt=None):
    """Validate form ownership and the ledger in the caller's write transaction."""
    markers={"journalVersion","workoutRevision"}
    if not (markers & data.keys()) and not diary_guard.stamp(db,uid):
        return data,False
    stale="训练或日记授权已变更，请刷新后重新核对。"
    revision=data.get("workoutRevision")
    if (data.get("journalVersion")!=diary_guard.journal_version(db,uid)
            or not isinstance(revision,str) or not re.fullmatch("[0-9a-f]{64}",revision)):
        raise workout_sets.StaleWorkout(stale)
    if revision!=workout_sets.revision(db,uid,store.records(db,uid,"workouts")):
        # A response may have been lost after commit. Only an existing receipt
        # can proceed to the service's signature and current-row proof checks.
        key=data.get("requestId")
        if not receipt or not isinstance(key,str) or not re.fullmatch("[a-zA-Z0-9_-]{8,80}",key):
            raise workout_sets.StaleWorkout(stale)
        if receipt=="squat":
            key=next_training._request_key("深蹲节奏",data)
        if not db.execute("SELECT 1 FROM workout_imports WHERE user_id=? AND request_key=?",(uid,key)).fetchone():
            raise workout_sets.StaleWorkout(stale)
    return {k:v for k,v in data.items() if k not in markers},True


def profile_form(db,uid,data):
    fields=dict(data)
    if fields.pop("profileRevision",None)!=diary_guard.profile_revision(db,uid):
        raise Problem(409,"档案、目标或授权已变化，请刷新后重新核对。")
    return fields


def plan_preconditions(db,uid):
    return {"profileRevision":diary_guard.profile_revision(db,uid),
            "planRevision":diary_guard.profile_revision(db,uid,planning=True)}


def planned_workout(row,catalog):
    allowed={"date","exerciseId","name","role","reason","notes","setRole","targets",
             "completedSets","done","failed",*next_training.PLAN_FIELDS}
    if (not isinstance(row,dict) or row.keys()-allowed or row.get("done",False) is not False
            or row.get("failed",False) is not False or type(row.get("completedSets",0)) is not int
            or row.get("completedSets",0)!=0):
        raise ValueError("计划只能包含待练安排，实做或失败尝试请单独记录。")
    ident=row.get("exerciseId")
    if (type(ident) is not int or ident not in catalog
            or "name" in row and row["name"]!=catalog[ident]["name"]):
        raise ValueError("请从动作库核对计划中的动作。")
    entry={k:v for k,v in row.items() if k not in ("name","role","reason")}
    if ("reason" in row and row.get("weight")==0 and "weightUnknown" not in row
            and workout_sets._needs_weight(catalog[ident],row.get("measure","reps"))):
        entry["weightUnknown"]=True
    return {**entry,"date":day(row.get("date")),"done":False,"completedSets":0}


def check_import(data):
    fields={"exerciseId","newExercise","sets","reps","weight","rest","durationSeconds","distanceMeters","phase",
            "measure","perSide","notes","failed","setRole","targets","completedSets","effort",
            "technique","side","weightUnknown"}
    # Legacy clients can post rows from /preview verbatim. These preview-only
    # labels are ignored by the writer and never become part of a receipt.
    metadata={"name","line","text","phaseSource","invalid","warning"}
    rows=data.get("rows")
    if (data.keys()-{"date","kind","confirm","rows","individualSets","requestId","shortcutHints","title"}
            or not isinstance(rows,list) or any(not isinstance(row,dict) or row.keys()-fields-metadata for row in rows)):
        raise ValueError("请重新打开训练导入预览。")


class Handler(BaseHTTPRequestHandler):
    server_version="ByTime/1.0"
    sys_version=""

    def __init__(self,*args,store=None,cache_dir=CACHE,**kwargs):
        self.store=store
        self.cache_dir=cache_dir
        super().__init__(*args,**kwargs)

    def log_message(self, format, *args):
        # BaseHTTPRequestHandler also logs malformed URLs outside do_GET.
        # Avoid recording its arguments or the caller's local file paths.
        pass

    def log_request(self, code="-", size="-"):
        # Request targets can contain dates, measurements and search strings.
        # Keep access logs out of the local console and packaged diagnostics.
        pass

    def bytes_out(self,status,body,kind,extra=None):
        self.headers_out(status,len(body),kind,extra)
        if self.command!="HEAD":
            self.wfile.write(body)

    def headers_out(self,status,length,kind,extra=None):
        self.send_response(status)
        self.send_header("Content-Type",kind)
        self.send_header("Content-Length",str(length))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Cross-Origin-Resource-Policy","same-origin")
        self.send_header("X-Frame-Options","DENY")
        self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        for key,val in (extra or {}).items():
            self.send_header(key,val)
        self.end_headers()

    def photo_request(self,db,uid,method,route,q,selected):
        if route=="meal-photos/consent" and method=="PUT":
            allowed=self.data().get("allowed")
            if type(allowed) is not bool:
                raise Problem(400,"请选择是否允许在本机保存照片。")
            db.execute("BEGIN IMMEDIATE")
            mealmedia.set_consent(db,uid,allowed)
            db.commit()
            self.json_out(200,{"allowed":allowed})
            return
        if route=="meal-photos" and method=="POST":
            mime=self.headers.get_content_type()
            try:length=int(self.headers.get("Content-Length","0"))
            except ValueError:raise Problem(400,"图片大小无效。") from None
            if length<=0 or length>mealmedia.MAX_FILE:
                raise Problem(413,"请选择五兆字节以内的图片。")
            if mime not in mealmedia.EXTENSIONS:
                raise Problem(415,"图片格式不受支持。")
            if mealmedia.consent(db,uid) is not True:
                raise Problem(403,"请先允许把饮食照片保存在本机。")
            data=self.read_body(length)
            if len(data)!=length:
                raise Problem(400,"图片未完整传输，请重试。")
            db.execute("BEGIN IMMEDIATE")
            if mealmedia.consent(db,uid) is not True:
                raise Problem(403,"本机保存权限已关闭。")
            photo=mealmedia.save(db,uid,selected,mime,data)
            db.commit()
            self.json_out(200,{"id":photo,"date":selected})
            return
        if route=="meal-photos/archive" and method=="GET":
            first,last=self.photo_dates(q)
            def build(zipped):
                meals=self.store.records(db,uid,"meals",first,last)
                mealmedia.archive(db,uid,meals,zipped,first,last)
            self.photo_archive(db,build,"meal-journal.zip","步时饮食日记.zip")
            return
        match=re.fullmatch(r"meal-photos/([1-9][0-9]{0,14})",route)
        if not match:
            raise Problem(404,"未找到这项照片操作。")
        ident=int(match[1])
        if method=="GET":
            row=db.execute("SELECT mime,content FROM meal_photos WHERE user_id=? AND id=?",(uid,ident)).fetchone()
            if row is None:raise Missing("未找到这张照片。")
            self.bytes_out(200,row["content"],row["mime"])
        elif method=="DELETE":
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("DELETE FROM meal_photos WHERE user_id=? AND id=?",(uid,ident)).rowcount:
                raise Missing("未找到这张照片。")
            db.commit()
            self.json_out(200,{"ok":True})
        else:
            raise Problem(405,"操作方式不受支持。")

    @staticmethod
    def photo_dates(q):
        first=day(q["from"]) if "from" in q else None
        last=day(q["to"]) if "to" in q else None
        if first and last and first>last:
            raise Problem(400,"开始日期不能晚于结束日期。")
        return first,last

    def photo_archive(self,db,build,ascii_name,filename):
        archive_cache=self.cache_dir/"archive"
        archive_cache.mkdir(parents=True,exist_ok=True)
        with SpooledTemporaryFile(max_size=4*1024*1024,mode="w+b",dir=archive_cache) as zipped:
            db.execute("BEGIN")
            build(zipped)
            db.commit()
            size=zipped.tell()
            zipped.seek(0)
            disposition=f"attachment; filename={ascii_name}; filename*=UTF-8''{quote(filename)}"
            self.headers_out(200,size,"application/zip",{"Content-Disposition":disposition})
            if self.command!="HEAD":
                copyfileobj(zipped,self.wfile,length=128*1024)

    def fitness_photo_request(self,db,uid,method,route,q,selected,host):
        origin=self.headers.get("Origin")
        local_site=self.headers.get("Sec-Fetch-Site") in (None,"none","same-origin")
        forwarded=forwarded_request(self.headers)
        if not ip_address(self.client_address[0]).is_loopback or not local_site or forwarded or (
            origin is not None and origin!="http://"+host
        ):
            raise Problem(403,"健身照片仅可在本机的步时窗口访问。")
        if route=="fitness-photos" and method=="GET":
            first,last=self.photo_dates(q)
            db.execute("BEGIN")
            self.json_out(200,fitnessmedia.list_images(db,uid,first,last))
            return
        if route=="fitness-photos" and method=="POST":
            try:
                length=int(self.headers.get("Content-Length","0"))
            except ValueError:
                raise Problem(400,"图片大小无效。") from None
            if not 0<length<=mealmedia.MAX_FILE:
                raise Problem(413,"请选择五兆字节以内的图片。")
            content=self.read_body(length)
            if len(content)!=length:
                raise Problem(400,"图片未完整传输，请重试。")
            if uid!=2:
                raise Problem(403,"请先切换到个人档案，再保存健身照片。")
            if selected>date.today().isoformat():
                raise Problem(400,"健身照片的记录日期不能晚于今天。")
            if self.headers.get_content_type()!=fitnessmedia.MIME:
                raise Problem(415,"请从步时选择可处理的照片。")
            db.execute("BEGIN IMMEDIATE")
            photo=fitnessmedia.save(db,uid,selected,content)
            db.commit()
            self.json_out(200,{"photo":photo})
            return
        if route=="fitness-photos/archive" and method=="GET":
            first,last=self.photo_dates(q)
            self.photo_archive(db,lambda zipped:fitnessmedia.archive(db,uid,first,last,zipped),
                               "fitness-photos.zip","步时健身相册.zip")
            return
        match=re.fullmatch(r"fitness-photos/([1-9][0-9]{0,14})",route)
        if not match:
            raise Problem(404,"未找到这项照片操作。")
        photo_id=int(match[1])
        if method=="GET":
            photo=fitnessmedia.get_photo(db,uid,photo_id)
            if photo is None:
                raise Missing("未找到这张健身照片。")
            self.bytes_out(200,photo["content"],fitnessmedia.MIME)
        elif method=="DELETE":
            db.execute("BEGIN IMMEDIATE")
            if not fitnessmedia.delete_photo(db,uid,photo_id):
                raise Missing("未找到这张健身照片。")
            db.commit()
            self.json_out(200,{"ok":True})
        else:
            raise Problem(405,"操作方式不受支持。")

    def read_body(self, length):
        self.body_read=True
        return self.rfile.read(length)

    def discard_rejected_body(self):
        # Windows may reset a closing socket with unread POST bytes, hiding the
        # 403/503 response. Discard small bodies without parsing or storing them.
        raw=self.headers.get("Content-Length","")
        if (getattr(self,"body_read",False) or self.headers.get("Transfer-Encoding")
            or not re.fullmatch(r"[0-9]{1,5}",raw) or not 0<int(raw)<=65536):
            return
        try:
            self.connection.settimeout(.15)
            self.read_body(int(raw))
        except OSError:
            pass

    def json_out(self,status,obj,extra=None):
        self.bytes_out(status,json.dumps(obj,ensure_ascii=False,allow_nan=False).encode("utf-8"),"application/json; charset=utf-8",extra)
        if status>=400 and self.close_connection:
            self.discard_rejected_body()

    def recognize_photo(self,db,uid,method):
        from backend import foodvision
        if method=="GET":
            self.json_out(200,foodvision.settings(db,uid))
            return
        if method!="POST":
            raise Problem(405,"操作方式不受支持。")
        approved=self.headers.get("X-Photo-Consent")=="yes"
        if not approved:
            raise Problem(403,"请先确认是否向识别服务发送这张照片。")
        try:
            length=int(self.headers.get("Content-Length","0"))
        except ValueError:
            raise Problem(400,"图片大小无效。") from None
        if not 0<length<=mealmedia.MAX_FILE:
            raise Problem(413,"请选择五兆字节以内的图片。")
        mime=self.headers.get_content_type()
        if mime not in mealmedia.EXTENSIONS:
            raise Problem(415,"不支持这种图片格式。")
        photo=self.read_body(length)
        if len(photo)!=length:
            raise Problem(400,"图片未完整传输。请重新选择照片。")
        token=self.headers.get("X-Photo-Token","")
        self.json_out(200,foodvision.recognize(db,uid,mime,photo,approved,token))

    def data(self, limit=160_000):
        if self.command == "DELETE" and not self.headers.get("Content-Length"):
            return {}
        if self.headers.get_content_type()!="application/json":
            raise Problem(415,"请使用受支持的记录格式。")
        try:
            n=int(self.headers.get("Content-Length","0"))
        except ValueError:
            raise Problem(400,"请求大小无效。")
        if n<0 or n>limit:
            raise Problem(413,"提交内容过大。")
        try:
            val=json.loads(self.read_body(n)) if n else {}
        except (ValueError,UnicodeError,RecursionError):
            raise Problem(400,"无法读取提交内容。") from None
        if not isinstance(val,dict):
            raise Problem(400,"记录格式无效。")
        return val

    def run(self):
        self.body_read=False
        method="GET" if self.command=="HEAD" else self.command
        try:
            raw_host=self.headers.get("Host","")
            host=urlsplit("//"+raw_host).hostname
            if host not in ("127.0.0.1","localhost","::1"):
                raise Problem(403,"仅可从本机访问。")
            if method!="GET":
                origin=self.headers.get("Origin")
                if (origin and origin!="http://"+raw_host) or self.headers.get("Sec-Fetch-Site")=="cross-site":
                    raise Problem(403,"不接受跨站提交。")
            url=urlsplit(self.path)
            path=unquote(url.path)
            if not path.startswith("/api/"):
                if method!="GET":
                    raise Problem(405,"操作方式不受支持。")
                if path == "/vendor/pose/pose_review.task":
                    self.bytes_out(200, review_landmarker(), "application/octet-stream")
                    return
                file=(WEB/(path.lstrip("/") or "index.html")).resolve()
                if not file.is_relative_to(WEB) or not file.is_file():
                    raise Problem(404,"页面不存在。")
                mime={".js":"text/javascript",".mjs":"text/javascript",".wasm":"application/wasm",".css":"text/css",".svg":"image/svg+xml",".html":"text/html"}.get(file.suffix.lower()) or mimetypes.guess_type(file.name)[0] or "application/octet-stream"
                self.bytes_out(200,file.read_bytes(),mime+("; charset=utf-8" if mime.startswith("text/") else ""))
                return
            q={k:v[-1] for k,v in parse_qs(url.query,keep_blank_values=True).items()}
            mode=q.get("mode","demo")
            if mode not in ("demo","personal"):
                raise Problem(400,"请选择个人或演示档案。")
            uid=1 if mode=="demo" else 2
            selected=day(q.get("date",date.today().isoformat()))
            route=path[len("/api/"):].rstrip("/")
            if route=="diet-patterns" and method=="GET":
                self.json_out(200,diet_patterns.library());return
            if route=="photo":
                if method=="GET":
                    self.json_out(200,{"configured":False,"photo":False,"message":"图片留在本机，尚未配置图像识别服务。"})
                elif method=="POST":
                    self.json_out(503,{"error":"尚未配置图像识别服务，可使用手动记录。"})
                else:
                    raise Problem(405,"操作方式不受支持。")
                return
            with closing(self.store.connect()) as db,db:
                if route in ("training-chat","training-chat/preview","training-chat/model","training-chat/cancel"):
                    if (self.headers.get("X-ByTime")!="training-chat" or forwarded_request(self.headers)
                            or method!="GET" and self.headers.get("Origin")!="http://"+raw_host):
                        raise Problem(403,"请在本机训练面板操作。")
                    if method=="GET" and route=="training-chat":
                        db.execute("BEGIN")
                        current=query_integer(q["current"],"当前组") if q.get("current") else None
                        result=training_chat.read(self.store,db,uid,selected,q.get("session"),current)
                        result["providers"]=training_chat_model.providers(db,uid,desktop=getattr(self,"desktop_chat",False))
                    elif method=="POST":
                        data=self.data(limit=16000)
                        if route=="training-chat/preview":
                            db.execute("BEGIN")
                            result=training_chat_model.preview(self.store,db,uid,selected,data,
                                                               desktop=getattr(self,"desktop_chat",False))
                        elif route=="training-chat/model":
                            result=training_chat_model.send(self.store,db,uid,selected,data)
                        elif route=="training-chat/cancel":
                            result=training_chat_model.cancel(self.store,db,uid,selected,data)
                        else:
                            db.execute("BEGIN IMMEDIATE")
                            result=training_chat.change(self.store,db,uid,selected,data)
                    else:
                        raise Problem(405,"操作方式不受支持。")
                    db.commit()
                    self.json_out(200,result)
                    return
                if route.startswith("diary/"):
                    if uid!=2 or method!="POST" or self.headers.get("X-ByTime")!="diary" or (
                        self.headers.get("Origin")!="http://"+raw_host or forwarded_request(self.headers)
                        or self.headers.get("Sec-Fetch-Site") not in (None,"same-origin")
                        or self.headers.get_content_type()!="application/json"
                        or not ip_address(self.client_address[0]).is_loopback):
                        raise Problem(403,"请在本机个人档案中操作。")
                    data=self.data(12*1024*1024)
                    db.execute("BEGIN IMMEDIATE")
                    try:
                        result=diary_sync.dispatch(self.store,db,uid,route[6:],data)
                        if route=="diary/status":
                            result["suggestedOrigin"]=diary_sync.site_hint(self.cache_dir)
                    except (KeyError,TypeError,RecursionError):
                        raise Problem(400,"请检查同步文件内容。") from None
                    db.commit()
                    self.json_out(200,result);return
                if route.split("/")[0] in ("schedule","devices","reminders"):
                    data = self.data(2*1024*1024) if method != "GET" else {}
                    self.json_out(200,local_agenda.dispatch(self.store,db,uid,selected,method,route,data));return
                if route=="fitness-photos" or route.startswith("fitness-photos/"):
                    self.fitness_photo_request(db,uid,method,route,q,selected,raw_host);return
                from backend import modelservice
                if route=="food-vision":
                    self.recognize_photo(db,uid,method);return
                if route=="meal-photos" or route.startswith("meal-photos/"):
                    self.photo_request(db,uid,method,route,q,selected);return
                if route == "shortcuts" and method in ("GET","POST"):
                    from backend import shortcuts
                    if method=="GET":
                        db.execute("BEGIN")
                        ref=q.get("meal")
                        if ref is not None:
                            if not re.fullmatch(r"[1-9][0-9]{0,18}",ref) or int(ref)>2**63-1:
                                raise ValueError("请重新选择一餐。")
                            result={"comparison":shortcuts.comparison(db,uid,int(ref))}
                        else:
                            result=shortcuts.read(db,uid)
                    else:
                        data=self.data()
                        db.execute("BEGIN IMMEDIATE")
                        result=shortcuts.change(db,uid,data)
                    db.commit();self.json_out(200,result);return
                if route == "bench-feedback" and method == "POST":
                    data = self.data()
                    db.execute("BEGIN IMMEDIATE")
                    feedback = bench_feedback.change(self.store, db, uid, data)
                    db.commit();self.json_out(200, feedback);return
                if route == "workout-step/receipt" and method == "POST":
                    data = self.data()
                    db.execute("BEGIN")
                    result = workout_sets.step_receipt(self.store, db, uid, data)
                    db.commit();self.json_out(200,result);return
                if route == "workout-step" and method == "POST":
                    data = self.data()
                    db.execute("BEGIN IMMEDIATE")
                    result = workout_sets.step(self.store, db, uid, data)
                    db.commit();self.json_out(200,result);return
                if route=="workout-sets":
                    if method=="GET":
                        exercise=q.get("exerciseId","")
                        edit=q.get("editId")
                        if (not re.fullmatch(r"[1-9][0-9]{0,14}",exercise)
                                or (edit is not None and not re.fullmatch(r"[1-9][0-9]{0,14}",edit))):
                            raise Problem(400,"请选择有效的训练动作或记录。")
                        db.execute("BEGIN")
                        self.json_out(200,workout_sets.preview(self.store,db,uid,selected,int(exercise),
                                                               q.get("kind","record"),int(edit) if edit else None));return
                    if method=="POST":
                        data=self.data(384*1024)
                        db.execute("BEGIN IMMEDIATE")
                        result=workout_sets.save(self.store,db,uid,data)
                        db.commit();self.json_out(200,result);return
                    raise Problem(405,"操作方式不受支持。")
                if route=="workout-sets/classify" and method=="POST":
                    self.json_out(200,{"phases":workout_sets.classify(self.data().get("rows"))});return
                if route=="training-planner/model-preview" and method=="GET":
                    db.execute("BEGIN")
                    state=self.store.state(db,uid,selected)
                    plan=training_planner.recommend(state,selected)
                    preview=training_plan_model.preview(db,uid,selected,plan,state,engine=q.get("engine"))
                    self.json_out(200,{key:value for key,value in preview.items() if not key.startswith("_")});return
                if route=="activity-trends" and method=="GET":
                    from backend import activity_trends
                    db.execute("BEGIN")
                    self.json_out(200,activity_trends.report(self.store,db,uid,selected,q.get("days","7")));return
                if route=="body-heatmap" and method=="GET":
                    span=query_integer(q.get("days","7"),"天数")
                    end=min(selected,date.today().isoformat())
                    start=body_heatmap.period_start(end,span)
                    exercise=query_integer(q["exercise"],"动作编号") if "exercise" in q else None
                    if exercise is not None and exercise not in {e["id"] for e in self.store.exercises(db,uid)}:
                        raise Problem(400,"请选择当前档案中的动作。")
                    rows=self.store.records(db,uid,"workouts",first=start,last=end)
                    self.json_out(200,body_heatmap.report(rows,end,span,exercise));return
                if route=="performance" and method=="GET":
                    db.execute("BEGIN")
                    workouts=self.store.records(db,uid,"workouts",last=selected)
                    metrics=self.store.records(db,uid,"metrics",last=selected)
                    self.json_out(200,performance.report(db,uid,selected,workouts,metrics));return
                benchmark=re.fullmatch(r"performance(?:/([1-9][0-9]{0,14}))?",route)
                if benchmark:
                    rec=benchmark.group(1)
                    if (rec is None and method!="POST") or (rec is not None and method not in ("PUT","DELETE")):
                        raise Problem(405,"操作方式不受支持。")
                    data=self.data() if method!="DELETE" else {}
                    db.execute("BEGIN IMMEDIATE")
                    result=performance.write(db,uid,method,int(rec) if rec else None,data)
                    db.commit();self.json_out(200,result);return
                if method=="GET":
                    db.execute("BEGIN")
                    if route=="report" and q.get("view")=="card":
                        from backend.reports import load_card
                        result=load_card(self.store,db,uid,q.get("from",selected),q.get("to",selected),
                                         q.get("bucket","day"),q.get("fields","training"))
                        self.json_out(200,result);return
                    if route=="companion":
                        today=date.today().isoformat()
                        local={"today":today, "profile":self.store.read_profile(db,uid),
                               "workouts":self.store.records(db,uid,"workouts",last=today),
                               "metrics":self.store.records(db,uid,"metrics",last=today)}
                        current=companion.summarize(local,current_only=True)["current"]
                        self.json_out(200,{"appearance":current["appearance"]});return
                    if route=="next-meal":
                        meals=self.store.records(db,uid,"meals",first=selected,last=selected)
                        self.json_out(200,next_meal.recommend(db,uid,selected,meals,"" if q.get("diet_pattern")=="none" else q.get("diet_pattern"),q.get("slot"),replace=q.get("replace")));return
                    if route=="next-training":
                        self.json_out(200,next_training.preview_for_db(db,uid,self.store,selected));return
                    if route=="training-planner":
                        result=training_planner.recommend(self.store.state(db,uid,selected),selected)
                        self.json_out(200,{**result,**plan_preconditions(db,uid)});return
                    if route=="model":
                        self.json_out(200,modelservice.settings(db,uid));return
                    if route=="energy":
                        span=query_integer(q.get("days","7"),"天数")
                        if not 1<=span<=90:raise Problem(400,"趋势范围应为一至九十天。")
                        start=max("1900-01-01",(date.fromisoformat(selected)-timedelta(days=span-1)).isoformat())
                        rows=self.store.records(db,uid,"meals",first=start,last=selected)
                        items=journal.energy_days(db,uid,rows,selected,span)
                        if q.get("trend")=="1" and any(item["budget"]["plans"] for item in items):
                            times=meal_plans.display_times(db,uid,start,selected)
                            for item in items:
                                if item["date"] in times:
                                    item["displayTimes"]=times[item["date"]]
                        self.json_out(200,{"items":items,
                                           **(journal.nutrition_chart(items,rows) if q.get("trend")=="1" else {}),
                                           "profileRevision":diary_guard.profile_revision(db,uid),
                                           "mealSnapshot":meal_changes.snapshot(db,uid)});return
                    if route in ("meals","workouts","metrics"):
                        self.json_out(200,{"items":self.store.records(db,uid,route,q.get("date",q.get("from")),q.get("date",q.get("to")))})
                        return
                    if route=="profile":
                        self.json_out(200,self.store.read_profile(db,uid))
                        return
                    if route not in ("state","export","coach","weekly","review","plan","report"):
                        raise Problem(404,"未找到这项内容。")
                    state=self.store.state(db,uid,selected)
                    if route == "state":
                        from backend import meal_photo_review
                        from backend.workout_summary import calendar_totals
                        meal_photo_review.decorate(db,uid,state["meals"])
                        state["trainingCalendar"] = calendar_totals(state)
                        state["companion"] = companion.summarize(state)
                        state["metrics"] = metric_changes.decorate(db,uid,state["metrics"])
                        state["journalVersion"] = diary_guard.journal_version(db,uid)
                        state["profileRevision"] = diary_guard.profile_revision(db,uid)
                        state["fixedTargets"] = next_meal.dated_targets(db, uid, state["today"])
                        local_agenda.attach(db,uid,state)
                        state["mealSnapshot"] = meal_changes.snapshot(db,uid)
                        state["workoutRevision"] = workout_sets.revision(db,uid,state["workouts"])
                        from backend.training_chat_store import focus_sessions
                        focus_sessions(db,uid,state)
                        state["benchFeedback"] = bench_feedback.state(db,uid,state["workouts"],state["today"])
                    if route=="report":
                        from backend.reports import build_report
                        self.json_out(200,build_report(state,q.get("from",selected),q.get("to",selected),q.get("bucket","day")));return
                    if route=="review":
                        self.json_out(200,modelservice.bind_review(db,uid,journal.review(state)));return
                    if route=="plan":
                        draft = training_planner.recommend(state,selected)["draft"]
                        # Training can be scheduled for another day. Energy
                        # adoption always starts today, regardless of that date.
                        today=state["today"]
                        if selected==today:
                            targets,mode,reason=state["dailyTargets"],state["nutritionMode"],state["nutritionReason"]
                        else:
                            targets,mode,reason=next_meal.planning_targets(db,uid,today)
                        current=targets["kcal"]
                        if mode=="自动":
                            # This is the same estimate as the daily budget. A
                            # cached profile weight is not a recent measurement.
                            draft.update(energyTarget=current, reason=reason, missing=[])
                        self.json_out(200,{**draft,**plan_preconditions(db,uid),"currentEnergy":current,
                                           "nutritionMode":mode,"energyDate":today});return
                    models=modelservice.settings(db,uid)
                    state["ai"].update(configured=models["configured"],photo=models.get("visionConfigured",False),
                                       visionConfigured=models.get("visionConfigured",False))
                    if state["ai"]["configured"]:
                        state["ai"]["message"]="已设置文字模型，可在训练复盘中按次授权使用。"
                    if route=="export":
                        self.json_out(200,{**state,"performanceBenchmarks":performance.records(db,uid),
                                          "schemaVersion":1,"exportedDate":date.today().isoformat()},
                                      {"Content-Disposition":'attachment; filename="by-time-'+mode+'.json"'})
                    else:
                        self.json_out(200, state["coach"] if route=="coach" else weekly(state) if route=="weekly" else state)
                    return
                data=self.data()
                if method == "PUT" and route == "daily-task":
                    db.execute("BEGIN IMMEDIATE")
                    result = local_agenda.update_task(db,uid,selected,data)
                    db.commit();self.json_out(200,result);return
                if method=="POST" and route=="meal-plans/preview":
                    db.execute("BEGIN")
                    self.json_out(200,meal_plans.preview(self.store,db,uid,data));return
                if method=="POST" and route=="meal-plans":
                    db.execute("BEGIN IMMEDIATE")
                    result=meal_plans.change(self.store,db,uid,data)
                    db.commit();self.json_out(200,result);return
                if method=="POST" and route=="meals/weigh":
                    price=self.store.read_profile(db,uid).get("canteenPrice")
                    self.json_out(200,canteen.weigh(data,price));return
                if method=="POST" and route=="meals/photo-draft":
                    self.json_out(200,meal_preview.photo_draft(data));return
                if method=="POST" and route=="meals/photo-estimate":
                    from backend import meal_photo_review
                    db.execute("BEGIN")
                    self.json_out(200,meal_photo_review.preview(self.store,db,uid,data));return
                if method=="POST" and route=="meals/photo-confirm":
                    db.execute("BEGIN IMMEDIATE")
                    result=meal_changes.change(self.store,db,uid,"POST",None,data,photo=True)
                    db.commit();self.json_out(200,result);return
                if method=="POST" and route=="meals/photo-note":
                    from backend import meal_photo_review
                    db.execute("BEGIN IMMEDIATE")
                    result=meal_photo_review.keep(self.store,db,uid,data)
                    db.commit();self.json_out(200,result);return
                if method=="POST" and route=="metrics/change":
                    if set(data)!={"method","rec","data"}:
                        raise Problem(400,"请重新打开身体记录。")
                    db.execute("BEGIN IMMEDIATE")
                    result=metric_changes.change(self.store,db,uid,data["method"],data["rec"],data["data"])
                    db.commit();self.json_out(200,result);return
                if method=="POST" and route=="meals/preview":
                    db.execute("BEGIN")
                    self.json_out(200,meal_preview.for_day(self.store,db,uid,data));return
                if method=="POST" and route=="meals/receipt":
                    db.execute("BEGIN")
                    self.json_out(200,meal_changes.check_receipt(db,uid,data));return
                if method=="POST" and route=="meals/undo":
                    db.execute("BEGIN IMMEDIATE")
                    result=meal_changes.change(self.store,db,uid,"UNDO",None,data)
                    db.commit();self.json_out(200,result);return
                if method=="POST" and route=="recipes/parse":
                    self.json_out(200,recipe_text.parse_recipe(data.get("text"), FOODS, DISH_REFERENCES.values()));return
                if method=="POST" and route=="next-training/history":
                    from backend import strength_history
                    self.json_out(200,strength_history.query(db,uid,self.store,data));return
                if method=="POST" and route=="next-training/parse":
                    self.json_out(200,next_training.parse_preferences(data.get("text")));return
                if method=="POST" and route=="next-training/preview":
                    db.execute("BEGIN")
                    result=next_training.preview_for_db(db,uid,self.store,selected,data.get("preferences"))
                    self.json_out(200,result);return
                if method=="POST" and route=="next-training/review":
                    db.execute("BEGIN")
                    self.json_out(200,next_training.review(db,uid,self.store,selected,data));return
                if method=="POST" and route in ("day-agent/describe","day-agent/preview","day-agent/apply","day-agent/undo"):
                    from backend import day_agent
                    action=route.split("/")[1]
                    readonly=action in ("preview","describe")
                    db.execute("BEGIN" if readonly else "BEGIN IMMEDIATE")
                    result=day_agent.dispatch(self.store,db,uid,action,data)
                    if not readonly:
                        db.commit()
                    self.json_out(200,result);return
                if method=="POST" and route in ("week-agent/preview","week-agent/lock","week-agent/apply","week-agent/undo"):
                    from backend import week_agent
                    action=route.split("/")[1]
                    db.execute("BEGIN" if action=="preview" else "BEGIN IMMEDIATE")
                    result=week_agent.dispatch(self.store,db,uid,action,data)
                    if action!="preview":
                        db.commit()
                    self.json_out(200,result);return
                if method=="POST" and route=="next-training/undo":
                    db.execute("BEGIN IMMEDIATE")
                    result=next_training.undo(db,uid,self.store,data)
                    db.commit();self.json_out(200,result);return
                if method=="POST" and route=="training-planner/preview":
                    db.execute("BEGIN")
                    result=training_planner.preview(self.store.state(db,uid,selected),selected,data)
                    self.json_out(200,result);return
                if method=="PUT" and route=="next-meal/preferences":
                    db.execute("BEGIN IMMEDIATE")
                    result=next_meal.edit_preferences(db,uid,data)
                    db.commit();self.json_out(200,result);return
                if method=="POST" and route in ("next-training/apply","training-video/confirm"):
                    db.execute("BEGIN IMMEDIATE")
                    if route=="next-training/apply":
                        result=next_training.apply(db,uid,self.store,selected,data,require_context=True)
                    else:
                        data,_=workout_form(self.store,db,uid,data,receipt="squat")
                        timing=data.get("videoTiming")
                        if (data.keys()-{"date","confirm","exerciseId","reps","weight","effort","fatigue","videoTiming","requestId"}
                                or not isinstance(timing,dict) or set(timing)!={"source","segments"}):
                            raise Problem(400,"请只提交已核对的深蹲次数和节奏。")
                        result=next_training.confirm_squat(db,uid,self.store,data)
                    db.commit();self.json_out(200,result);return
                if method=="PUT" and route=="training-planner":
                    db.execute("BEGIN IMMEDIATE")
                    self.store.write(db,uid,"profile","PUT",None,{"trainingPlanner":profile_form(db,uid,data)})
                    result=training_planner.recommend(self.store.state(db,uid,selected),selected)
                    result.update(plan_preconditions(db,uid))
                    db.commit();self.json_out(200,result);return
                if method=="POST" and route=="training-planner/model-generate":
                    db.execute("BEGIN")
                    state=self.store.state(db,uid,selected)
                    plan=training_planner.recommend(state,selected)
                    model_plan=training_plan_model.preview(db,uid,selected,plan,state,engine=q.get("engine"))
                    db.commit()
                    self.json_out(200,training_plan_model.generate(model_plan["_connection"],data,model_plan));return
                if method=="POST" and route=="workout-import/preview":
                    self.json_out(200,workout_import.preview_request(data,self.store.exercises(db,uid)));return
                if method=="POST" and route=="workout-import/apply":
                    db.execute("BEGIN IMMEDIATE")
                    data,_=workout_form(self.store,db,uid,data,receipt="import")
                    check_import(data)
                    output=workout_import.apply_batch(db,uid,data,self.store,day)
                    db.commit();self.json_out(200,output);return
                if route=="model" and method in ("PUT","DELETE"):
                    db.execute("BEGIN IMMEDIATE")
                    output=modelservice.update(db,uid,data) if method=="PUT" else modelservice.clear(db,uid)
                    db.commit();self.json_out(200,output);return
                if route=="model/test" and method=="POST":
                    self.json_out(200,modelservice.test(db,uid,data));return
                if route=="review/generate" and method=="POST":
                    db.execute("BEGIN")
                    review=modelservice.bind_review(db,uid,journal.review(self.store.state(db,uid,selected)))
                    if not review["logged"]:raise Problem(400,"请先记录实际完成的训练。")
                    self.json_out(200,modelservice.generate(db,uid,data,review));return
                if route=="nutrition-day" and method=="PUT":
                    d=day(data.get("date"))
                    if type(data.get("completed")) is not bool:raise Problem(400,"请确认这天的餐食是否记完。")
                    db.execute("BEGIN IMMEDIATE")
                    if (("dayRevision" in data or diary_guard.stamp(db,uid)) and
                            data.get("dayRevision") != meal_changes.day_revision(db,uid,d)):
                        raise Problem(409,meal_changes.CHANGED)
                    if data["completed"]:
                        if d>date.today().isoformat():raise Problem(400,"未来日期不能标记为已记完。")
                        if not db.execute("SELECT 1 FROM meals WHERE user_id=? AND date=?",(uid,d)).fetchone():raise Problem(400,"请先记录当天的餐食。")
                        db.execute("INSERT OR IGNORE INTO meal_days VALUES (?,?)",(uid,d))
                    else:
                        db.execute("DELETE FROM meal_days WHERE user_id=? AND date=?",(uid,d))
                    db.commit();self.json_out(200,{"ok":True});return
                if route=="plan/apply" and method=="POST":
                    db.execute("BEGIN IMMEDIATE")
                    data,_=workout_form(self.store,db,uid,data)
                    if data.pop("planRevision",None)!=diary_guard.profile_revision(db,uid,planning=True):
                        raise Problem(409,"训练依据、档案或目标已变化，请刷新后重新核对。")
                    if data.keys()-{"confirm","energyTarget","workouts"}:
                        raise Problem(400,"请重新核对计划。")
                    if data.get("confirm") is not True:raise Problem(400,"请确认需要采用的建议。")
                    workouts=data.get("workouts",[])
                    if not isinstance(workouts,list) or len(workouts)>50:raise Problem(400,"单次最多采用五十项动作安排。")
                    if not workouts and data.get("energyTarget") is None:raise Problem(400,"请先选择一项要采用的建议。")
                    catalog=self.store.exercise_map(db,uid)
                    applied=0
                    if data.get("energyTarget") is not None:
                        # Recompute in this transaction, not from browser-supplied profile values.
                        today=date.today().isoformat()
                        state=self.store.state(db,uid,today)
                        if state["nutritionMode"]=="自动":
                            raise Problem(400,"正在使用自动估算。如需固定目标，请先在档案中切换。")
                        proposal=training_planner.recommend(state,today)["draft"]
                        if type(data["energyTarget"]) is not int or proposal.get("energyTarget")!=data["energyTarget"]:
                            raise Problem(400,"请采用当前显示的能量建议，或在档案中手动设置。")
                        self.store.write(db,uid,"profile","PUT",None,{"energyTarget":data["energyTarget"]})
                        journal.write_target(db,uid,date.today().isoformat(),self.store.read_profile(db,uid)["energyTarget"],"已采纳建议")
                    existing={(w["date"],w["exerciseId"]) for w in self.store.records(db,uid,"workouts")}
                    for draft in workouts:
                        w=planned_workout(draft,catalog)
                        k=(w["date"],w["exerciseId"])
                        if k in existing:continue
                        self.store.write(db,uid,"workouts","POST",None,w)
                        existing.add(k);applied+=1
                    db.commit();self.json_out(200,{"ok":True,"created":applied,"skipped":len(workouts)-applied});return
                if method=="POST" and route in ("parse","coach"):
                    t=data.get("text")
                    if not isinstance(t,str) or not 1<=len(t.strip())<=2000:
                        raise Problem(400,"请填写一至两千字的内容。")
                    if route=="parse":
                        self.json_out(200,parse_meal(t.strip(),FOODS))
                    else:
                        db.execute("BEGIN")
                        self.json_out(200,{"reply":reply(t,self.store.state(db,uid,selected)),"source":"本地规则"})
                    return
                matched=re.fullmatch(r"(meals|workouts|metrics|profile)(?:/([1-9][0-9]{0,14}))?",route)
                if not matched:
                    raise Problem(404,"未找到这项内容。")
                kind,rec=matched.groups()
                if ((kind=="profile" and (method!="PUT" or rec is not None))
                    or (kind!="profile" and (method=="POST")!=(rec is None))):
                    raise Problem(405,"操作方式不受支持。")
                db.execute("BEGIN IMMEDIATE")
                if kind=="meals":
                    result=meal_changes.change(self.store,db,uid,method,int(rec) if rec else None,data)
                elif kind=="metrics":
                    result=metric_changes.legacy(self.store,db,uid,method,int(rec) if rec else None,data)
                elif kind=="workouts":
                    data,versioned=workout_form(self.store,db,uid,data)
                    result=self.store.single_workout(db,uid,method,int(rec) if rec else None,data,versioned=versioned)
                else:
                    result=self.store.write(db,uid,kind,method,int(rec) if rec else None,profile_form(db,uid,data))
                db.commit()
                self.json_out(200,result)
        except Problem as exc:
            self.json_out(exc.status,{"error":exc.message})
        except Missing as exc:
            self.json_out(404,{"error":str(exc)})
        except (workout_sets.StaleWorkout,meal_changes.StaleMeal,metric_changes.StaleMetric) as exc:
            self.json_out(409,{"error":str(exc)})
        except (ValueError,OverflowError) as exc:
            msg=str(exc)
            # Platform exceptions may contain the field itself. Keep only short
            # application messages and never reflect filenames, URLs or quotes.
            safe=(type(exc) is ValueError and len(msg)<=160
                  and re.match(r"^[\u4e00-\u9fff]",msg)
                  and not re.search(r"[\x00-\x1f'\"「」/\\@]",msg))
            self.json_out(400,{"error":msg if safe else "提交内容无效，请核对填写的数值和单位。"})
        except (ConnectionResetError,BrokenPipeError):
            pass
        except Exception:
            # A traceback can include diary text, local paths or a rejected secret.
            print("本机服务请求异常，已隐藏请求内容。",file=sys.stderr)
            self.json_out(500,{"error":"本地服务暂时无法完成此操作。"})

    do_GET=do_POST=do_PUT=do_DELETE=do_HEAD=run


def main():
    parser=ArgumentParser(description="启动运动与营养管理本地服务。")
    parser.add_argument("--port",type=int,default=8765)
    parser.add_argument("--db",default=os.getenv("BYTIME_DB") or str(ROOT/"database/bytime.sqlite3"))
    args=parser.parse_args()
    temporary=CACHE/"tmp"
    temporary.mkdir(parents=True,exist_ok=True)
    for variable in ("TMPDIR","TEMP","TMP"):
        os.environ[variable]=str(temporary)
    server=LocalHTTPServer(("127.0.0.1",args.port),partial(Handler,store=Store(args.db)))
    print(f"本地访问地址 http://127.0.0.1:{server.server_port}",flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


class LocalHTTPServer(ThreadingHTTPServer):
    # The dashboard opens several local stylesheet/script connections together.
    request_queue_size = 64

    def handle_error(self, request, client_address):
        # Failures before the application handler runs can include request text.
        print("本机连接处理失败，已隐藏请求内容。",file=sys.stderr)


if __name__=="__main__":
    main()
