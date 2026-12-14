"""Local reminders on the tray owner thread. The WebView handles visible notifications."""
from contextlib import closing
import logging
import sqlite3
from backend import reminders


class DesktopReminders:
    def __init__(self, store, companion):
        self.store, self.companion = store, companion
        self.tray = self.timer = self.uid = None

    def reminder_profile(self, mode):
        if mode not in ('demo','personal',None):
            return False
        def select():
            self.uid = {'demo':1,'personal':2}.get(mode)
            return True
        # Same local-window and owner-thread check as the desktop companion.
        return self.companion._local(select)

    def attach(self, tray):
        self.tray = tray
        self.timer = tray.forms.Timer()
        self.timer.Interval = 20000
        self.timer.Tick += self.tick
        self.timer.Start()
        tray.icon.BalloonTipClicked += tray.restore

    def tick(self, *_):
        tray = self.tray
        if not self.uid or not tray or not tray.active or tray.quitting or tray.form.Visible:
            return
        try:
            with closing(self.store.connect()) as db,db:
                db.execute('PRAGMA busy_timeout=60')
                db.execute('BEGIN IMMEDIATE')
                event=reminders.claim(self.store,db,self.uid)
                if event:
                    title='步时 · 演示数据' if self.uid==1 else '步时'
                    tray.icon.ShowBalloonTip(8000,title,event['label']+' · 打开日程可延后或取消',tray.forms.ToolTipIcon.Info)
        except sqlite3.OperationalError:
            # Busy writers take priority. The next tick retries before the grace period expires.
            return
        except Exception:
            logging.getLogger(__name__).warning('系统托盘暂时无法显示提醒。')

    def dispose(self):
        self.uid=None
        if self.timer is not None:
            self.timer.Stop()
            self.timer.Dispose()
            self.timer=None
        self.tray=None
