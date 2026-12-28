"""Local reminders on the tray owner thread. The WebView handles visible notifications."""
from contextlib import closing
import json
import logging
import os
import sqlite3
from backend import reminders


class DesktopReminders:
    def __init__(self, store, companion):
        self.store, self.companion = store, companion
        self.tray = self.timer = self.uid = None
        self.last_alert = None
        self.pending_clicks = 0
        self._generation = 0
        self._delivering = False
        self.mixed_profiles = False
        self.test_sink = os.environ.get('BYTIME_NOTIFICATION_TEST') == 'isolated'

    def reminder_profile(self, mode):
        if mode not in ('demo','personal',None,'capability','personal-status'):
            return False
        def select():
            if mode == 'capability':
                return 'isolated' if self.test_sink else 'native'
            if mode == 'personal-status':
                # Pure status read. Never switch profile, register the tray,
                # inspect reminder content, claim or send a notification.
                if self.uid != 2:
                    return 'inactive'
                if not self.tray or not self.tray.active or self.tray.quitting or not self.timer:
                    return 'foreground'
                return 'isolated' if self.test_sink else 'native'
            uid = {'demo':1,'personal':2}.get(mode)
            if uid != self.uid:
                self._generation += 1
                self.last_alert = None
                # A WinForms click does not say which notification was clicked.
                # Do not bring a different profile to the foreground.
                self.mixed_profiles = self.pending_clicks > 0
            self.uid = uid
            return True
        # Same local-window and owner-thread check as the desktop companion.
        return self.companion._local(select)

    def attach(self, tray):
        self.tray = tray
        self.timer = tray.forms.Timer()
        self.timer.Interval = 20000
        self.timer.Tick += self.tick
        self.timer.Start()
        tray.icon.BalloonTipClicked += self.open_last

    def open_last(self, *_):
        tray = self.tray
        if not tray or not tray.active or tray.quitting:
            return
        alert = None if self.mixed_profiles else self.last_alert
        self.pending_clicks = max(0, self.pending_clicks - 1)
        if not self.pending_clicks:
            self.last_alert = None
            self.mixed_profiles = False
        uid, generation = self.uid, self._generation
        if not alert or not uid or alert.get('mode') != ('demo' if uid == 1 else 'personal'):
            return
        # Never pass body, health readings or records into a system notification,
        # nor dispatch anything to the private sign-in page.
        try:
            host = self.companion
            if host.closed or str(host.host.webview.Source.GetLeftPart(host._path_part())) != host.url:
                return
            tray.restore()
            # Showing the window can process pending navigation and profile changes.
            if (self.tray is not tray or self._generation != generation
                    or not tray.active or tray.quitting or host.closed or uid != self.uid
                    or str(host.host.webview.Source.GetLeftPart(host._path_part())) != host.url):
                return
            host.host.webview.CoreWebView2.ExecuteScriptAsync(
                "window.dispatchEvent(new CustomEvent('bytime-reminder',{detail:" +
                json.dumps(alert) + "}))")
        except Exception:
            logging.getLogger(__name__).warning('请在日程中查看提醒。')

    def _show(self, tray, uid):
        if self.test_sink:
            return
        title = '步时 · 演示数据' if uid == 1 else '步时'
        tray.icon.ShowBalloonTip(8000, title, '一项日程待查看，点击打开步时。', tray.forms.ToolTipIcon.Info)

    def tick(self, *_):
        tray = self.tray
        if self._delivering or not self.uid or not tray or not tray.active or tray.quitting or tray.form.Visible:
            return
        self._delivering = True
        try:
            uid, generation = self.uid, self._generation
            with closing(self.store.connect()) as db,db:
                db.execute('PRAGMA busy_timeout=60')
                db.execute('BEGIN IMMEDIATE')
                event = reminders.claim(self.store, db, uid, channel='test' if self.test_sink else 'tray')
                if not event:
                    return
                # The durable claim survives a process exit or a lost receipt.
                db.commit()
                db.execute('BEGIN IMMEDIATE')
                reminders.validate(self.store, db, uid, event)
                if (self.tray is not tray or generation != self._generation or uid != self.uid
                        or not tray.active or tray.quitting or tray.form.Visible):
                    reminders.receipt(self.store, db, uid, {**event, 'outcome':'failed'})
                    return
                # WinForms may re-enter this object from ShowBalloonTip.
                # Register the click before calling it. Never restore a stale
                # profile or resurrect a click that has already been consumed.
                self.pending_clicks += 1
                pending = self.pending_clicks
                mode = 'demo' if uid == 1 else 'personal'
                self.last_alert = {'mode': mode, 'review': True}
                try:
                    self._show(tray, uid)
                except Exception:
                    if self.tray is tray and self.pending_clicks == pending:
                        self.pending_clicks -= 1
                        if not self.pending_clicks:
                            self.last_alert = None
                            self.mixed_profiles = False
                    reminders.receipt(self.store, db, uid, {**event, 'outcome':'failed'})
                    logging.getLogger(__name__).warning('系统托盘暂时无法受理提醒。')
                    return
                # WinForms does not identify the balloon in the click event.
                # A timeout does not prove the old item left Notification Center.
                # When ambiguous, never open the latest event on a guessed ID.
                # Keep only a count and the current profile's review shortcut.
                accepted = reminders.receipt(self.store, db, uid, {**event, 'outcome':'accepted'})
                if (self.tray is not tray or tray.quitting or not tray.active or self._generation != generation
                        or self.uid != uid or getattr(self.companion, 'closed', False) or self.mixed_profiles):
                    return
                if self.pending_clicks == pending == 1:
                    self.last_alert = {key:accepted[key] for key in ('date', 'task', 'at', 'revision')}
                    self.last_alert['mode'] = mode
        except ValueError:
            # Another writer changed the task or disabled reminders after claim.
            return
        except sqlite3.OperationalError:
            # Busy writers take priority. The next tick retries before the grace period expires.
            return
        except Exception:
            logging.getLogger(__name__).warning('系统托盘暂时无法显示提醒。')
        finally:
            self._delivering = False

    def dispose(self):
        self._generation += 1
        self.uid=None
        self.last_alert=None
        self.pending_clicks=0
        self.mixed_profiles=False
        if self.timer is not None:
            self.timer.Stop()
            self.timer.Dispose()
            self.timer=None
        self.tray=None
