"""Second, synthetic diary for the browser test. No network, live profile or credentials."""
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import diary_auto as auto
from backend.store import Store
from test_diary_auto import Journal, ORIGIN


def run(folder,phase):
    path=Path(folder).resolve()
    db_path=(path/"test.sqlite3").resolve()
    if (path.parent!=ROOT/".cache"/"test-browser" or not path.name.startswith("bytime-browser-")
            or db_path.parent!=path or not db_path.is_file() or phase not in ("start","pull","push")):
        raise ValueError("临时测试档案无效")
    today=date.today()
    future=(today+timedelta(days=2)).isoformat()
    target=(today+timedelta(days=1)).isoformat()
    store=Store(db_path)
    with closing(store.connect()) as db,db:
        if phase=="start":
            config=auto.new_grant(ORIGIN,today.isoformat(),["training"])
            config=auto.bind(db,config,Journal(config).policy)
        else:
            config=auto.grant(db)
        assert config["origin"]==ORIGIN
    peer=Journal(config)
    peer.features.update(trainingSteps=True,checkBatch=True)
    bench=dict(name="平板卧推",kg=42,sets=3,reps=5,phase="正式",measure="reps",completedSets=0)
    peer.change("work","bench",bench)
    if phase!="start":
        peer.change("work","bench",dict(bench,completedSets=3))
        peer.change("work","warm",dict(bench,phase="热身",kg=20,sets=2,completedSets=2))
        peer.change("work","future",dict(bench,kg=39),future)
    for _ in range(2):
        report=auto.Cycle(store,config,peer).run()
        assert not any(report[k] for k in ("conflicts","invalid","holds")),report
    if phase=="push":
        values=list(peer.records(target)["records"].values())
        assert len(values)==3 and all(r["completedSets"]==0 and r["phase"]=="活动度" for r in values)
        assert not any("messages" in str(q) or "outline" in str(q) for q in peer.calls)
        assert sorted(r["seconds"] for r in values)==[60,60,720]


if __name__=="__main__":
    run(*sys.argv[1:])
