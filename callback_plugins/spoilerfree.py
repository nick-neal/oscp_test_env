# -*- coding: utf-8 -*-
from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r"""
name: spoilerfree
type: stdout
short_description: Progress output that does not reveal how the lab is built
description:
  - Prints plays, a progress indicator and a per-host summary, but never task
    names or task results, so watching the build does not spoil the exam.
  - Set the environment variable LAB_SPOILERS=1 to print task names and the
    full error of any failure (this reveals how boxes are configured).
"""

import os
import time

from ansible import constants as C
from ansible.plugins.callback import CallbackBase


class CallbackModule(CallbackBase):
    CALLBACK_VERSION = 2.0
    CALLBACK_TYPE = "stdout"
    CALLBACK_NAME = "spoilerfree"

    def __init__(self):
        super(CallbackModule, self).__init__()
        self.spoilers = os.environ.get("LAB_SPOILERS") == "1"
        self.step = 0
        self.play_started = None
        self.ticks = 0
        self.failed_hosts = set()

    # -- helpers ---------------------------------------------------------------
    def _line(self, msg, color=None):
        self._end_ticks()
        self._display.display(msg, color=color)

    def _tick(self, char="."):
        if self.spoilers:
            return
        self._display.display(char, newline=False)
        self.ticks += 1
        if self.ticks % 80 == 0:
            self._display.display("")

    def _end_ticks(self):
        if self.ticks:
            self._display.display("")
            self.ticks = 0

    def _elapsed(self):
        if not self.play_started:
            return ""
        secs = int(time.time() - self.play_started)
        return " (%dm%02ds)" % (secs // 60, secs % 60)

    # -- playbook events -----------------------------------------------------------
    def v2_playbook_on_start(self, playbook):
        name = os.path.basename(getattr(playbook, "_file_name", "") or "playbook")
        mode = "details shown" if self.spoilers else "details hidden; LAB_SPOILERS=1 shows them"
        self._line("OSCP mock lab: %s  [%s]" % (name, mode), color=C.COLOR_VERBOSE)

    def v2_playbook_on_play_start(self, play):
        if self.play_started:
            self._line("   done%s" % self._elapsed(), color=C.COLOR_SKIP)
        self.play_started = time.time()
        name = play.get_name().strip() or "play"
        self._line("\n== %s" % name, color=C.COLOR_HIGHLIGHT)

    def v2_playbook_on_task_start(self, task, is_conditional):
        self.step += 1
        if self.spoilers:
            self._line("  [%d] %s" % (self.step, task.get_name().strip()))

    def v2_playbook_on_handler_task_start(self, task):
        self.v2_playbook_on_task_start(task, False)

    # -- runner events -----------------------------------------------------------
    def v2_runner_on_ok(self, result):
        # Tasks tagged "announce" are written to be spoiler-free: print their message.
        if "announce" in (result._task.tags or []) and "msg" in result._result:
            self._end_ticks()
            msg = result._result["msg"]
            lines = msg if isinstance(msg, list) else str(msg).splitlines()
            for line in lines:
                self._line("  " + str(line), color=C.COLOR_OK)
            return
        self._tick("+" if result._result.get("changed") else ".")

    def v2_runner_on_skipped(self, result):
        pass

    def v2_runner_on_failed(self, result, ignore_errors=False):
        if ignore_errors:
            self._tick("~")
            return
        host = result._host.get_name()
        self.failed_hosts.add(host)
        self._line("  FAILED: %s at step %d" % (host, self.step), color=C.COLOR_ERROR)
        tags = result._task.tags or []
        if ("explain" in tags or "announce" in tags) and result._result.get("msg") and not self.spoilers:
            # Infrastructure checks tagged "explain" carry a spoiler-free message.
            msg = result._result["msg"]
            lines = msg if isinstance(msg, list) else str(msg).strip().splitlines()
            for line in lines:
                self._line("    " + str(line), color=C.COLOR_ERROR)
        elif self.spoilers:
            self._line("    task: %s  (%s)" % (result._task.get_name().strip(), result._task.get_path()),
                       color=C.COLOR_ERROR)
            self._line(self._dump_results(result._result, indent=4), color=C.COLOR_ERROR)
        else:
            self._line("    Re-run with LAB_SPOILERS=1 to see the task and error message "
                       "(this reveals lab internals).", color=C.COLOR_ERROR)

    def v2_runner_on_unreachable(self, result):
        host = result._host.get_name()
        self.failed_hosts.add(host)
        msg = result._result.get("msg", "")
        self._line("  UNREACHABLE: %s  %s" % (host, msg), color=C.COLOR_UNREACHABLE)

    def v2_runner_retry(self, result):
        host = result._host.get_name()
        attempts = result._result.get("attempts", "?")
        retries = result._result.get("retries", "?")
        self._line("  ... %s still waiting (%s/%s)" % (host, attempts, retries), color=C.COLOR_SKIP)

    def v2_runner_on_async_poll(self, result):
        self._tick(":")

    # -- end ------------------------------------------------------------------------
    def v2_playbook_on_stats(self, stats):
        if self.play_started:
            self._line("   done%s" % self._elapsed(), color=C.COLOR_SKIP)
        self._line("\n== Summary", color=C.COLOR_HIGHLIGHT)
        for host in sorted(stats.processed.keys()):
            s = stats.summarize(host)
            color = C.COLOR_OK
            if s["failures"] or s["unreachable"]:
                color = C.COLOR_ERROR
            elif s["changed"]:
                color = C.COLOR_CHANGED
            self._line("  %-12s ok=%-4d changed=%-4d failed=%-3d unreachable=%d"
                       % (host, s["ok"], s["changed"], s["failures"], s["unreachable"]), color=color)
        if self.failed_hosts:
            self._line("\nSome hosts failed. Fixes are usually: re-run the same command (most steps "
                       "are idempotent), or re-run with LAB_SPOILERS=1 to see what broke.",
                       color=C.COLOR_ERROR)
