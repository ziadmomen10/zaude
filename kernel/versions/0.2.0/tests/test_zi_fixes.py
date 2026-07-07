"""test_zi_fixes.py (v0.2.0) — regression locks for the 2026-07-07 board sweep:
ZI-002/ZI-005 (kernel-attested test evidence + exit enforcement), ZI-006 (onboard mode flip),
ZI-007 (router flow coverage), ZI-008 (board shows live sub-trace status).
Run: unittest discover.
"""
from _helpers import *  # noqa: F401,F403
from lib import router  # noqa: E402


class CliCase(TmpCase):
    def _cli(self, *a):
        return subprocess.run([sys.executable, os.path.join(VROOT, "cli.py"), "--path", self.tmp]
                              + list(a), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def _artifact(self, name):
        p = os.path.join(self.tmp, ".zaude", "artifacts", name)
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)

    def _to_implemented(self):
        self._cli("onboard", "--slug", "proj", "--text", "x")
        self._cli("fast", "--note", "n", "--tier", "T1")
        self._cli("implement")


class TestEvidenceTests(CliCase):
    """ZI-002 + ZI-005: /test evidence is honest by construction."""

    def test_run_executes_and_records_real_zero_exit(self):
        self._to_implemented()
        r = self._cli("test", "--run", '%s -c "import sys; sys.exit(0)"' % sys.executable)
        self.assertEqual(r.returncode, 0, r.stderr)
        art = self._artifact("test-results.json")
        self.assertEqual(art["exit"], 0)
        self.assertEqual(art["attested_by"], "kernel")
        self.assertIn("duration_s", art)

    def test_run_nonzero_refuses_without_allow_fail(self):
        self._to_implemented()
        r = self._cli("test", "--run", '%s -c "import sys; sys.exit(2)"' % sys.executable)
        self.assertEqual(r.returncode, 3)
        self.assertIn("exit 2", r.stderr)
        # transition must NOT have happened
        s = self._cli("status")
        self.assertIn('"current_state": "Implemented"', s.stdout)

    def test_attested_nonzero_refuses_then_allow_fail_records_reason(self):
        self._to_implemented()
        r = self._cli("test", "--cmd", "pytest", "--exit", "1")
        self.assertEqual(r.returncode, 3)
        r2 = self._cli("test", "--cmd", "pytest", "--exit", "1",
                       "--allow-fail", "known flaky suite; tracked in ZI-999")
        self.assertEqual(r2.returncode, 0, r2.stderr)
        art = self._artifact("test-results.json")
        self.assertEqual(art["allow_fail_reason"], "known flaky suite; tracked in ZI-999")
        self.assertEqual(art["attested_by"], "driver")

    def test_run_wrong_state_refuses_without_executing(self):
        """Panel round-2 (kimi HIGH): --run must not spawn the command when the transition is
        guaranteed to refuse."""
        self._cli("onboard", "--slug", "proj", "--text", "x")          # state Intake, not Implemented
        probe = os.path.join(self.tmp, "probe.txt")
        r = self._cli("test", "--run", '%s -c "open(r\'%s\',\'w\').write(\'ran\')"'
                      % (sys.executable, probe.replace("\\", "\\\\")))
        self.assertEqual(r.returncode, 3)
        self.assertIn("nothing was executed", r.stderr)
        self.assertFalse(os.path.exists(probe))                        # the command never ran

    def test_ship_refuses_missing_test_evidence(self):
        """Codex r2: absent/unreadable test evidence fails CLOSED like the sibling checks."""
        self._to_implemented()
        self._cli("test", "--cmd", "t", "--exit", "0")
        self._cli("review", "--summary", "s", "--unresolved", "0")
        self._cli("verify", "--built", "b", "--health", "h", "--probe", "p")
        self._cli("shippable")
        os.remove(os.path.join(self.tmp, ".zaude", "artifacts", "test-results.json"))
        r = self._cli("ship", "--deploy-id", "d", "--rollback", "r")
        self.assertEqual(r.returncode, 3)
        self.assertIn("missing/unreadable", r.stderr)

    def test_ship_test_evidence_waiver_unblocks_legacy_trace(self):
        """Panel round-2 (lens M): a legally-recorded non-zero exit past Tested must have an
        explicit, logged escape — /waive --gate test-evidence — not a permanent wedge."""
        self._to_implemented()
        self._cli("test", "--cmd", "t", "--exit", "0")
        self._cli("review", "--summary", "s", "--unresolved", "0")
        self._cli("verify", "--built", "b", "--health", "h", "--probe", "p")
        self._cli("shippable")
        p = os.path.join(self.tmp, ".zaude", "artifacts", "test-results.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"cmd": "t", "exit": 1}, f)                      # legacy-style failing row
        self.assertEqual(self._cli("ship", "--deploy-id", "d", "--rollback", "r").returncode, 3)
        self._cli("waive", "--gate", "test-evidence", "--reason", "legacy pre-upgrade trace", "--by", "op")
        r = self._cli("ship", "--deploy-id", "d", "--rollback", "r")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_run_binary_and_huge_output_records_honestly(self):
        """Panel round-1 regression: binary bytes + a huge stdout must neither crash the kernel
        nor falsely record exit 127; the recorded tail stays bounded."""
        self._to_implemented()
        sp = os.path.join(self.tmp, "noisy.py")
        with open(sp, "w", encoding="utf-8") as f:
            f.write("import sys, os\n"
                    "os.write(1, b'\\xff\\xfe' * 10)\n"
                    "sys.stdout.flush()\n"
                    "print('x' * 100000)\n"
                    "sys.exit(0)\n")
        r = self._cli("test", "--run", '"%s" "%s"' % (sys.executable, sp))
        self.assertEqual(r.returncode, 0, r.stderr)
        art = self._artifact("test-results.json")
        self.assertEqual(art["exit"], 0)                       # honest, not a false 127
        self.assertEqual(art["attested_by"], "kernel")
        self.assertLessEqual(len(art["output_tail"]), 2000)   # bounded evidence

    def test_run_and_cmd_are_mutually_exclusive(self):
        self._to_implemented()
        self.assertEqual(self._cli("test").returncode, 3)                       # neither
        self.assertEqual(self._cli("test", "--run", "x", "--cmd", "y",
                                   "--exit", "0").returncode, 3)                # both
        self.assertEqual(self._cli("test", "--cmd", "y").returncode, 3)         # --cmd sans --exit
        r = self._cli("test", "--run", "x", "--exit", "0")                      # --exit with --run
        self.assertEqual(r.returncode, 3)
        self.assertIn("cannot be combined", r.stderr)

    def test_ship_refuses_allowed_fail_free_path_still_ships(self):
        """ZI-005 ship-gate: non-zero recorded exit blocks /ship; allow-fail unblocks it."""
        self._to_implemented()
        self._cli("test", "--cmd", "t", "--exit", "1", "--allow-fail", "reason r")
        self._cli("review", "--summary", "s", "--unresolved", "0")
        self._cli("verify", "--built", "b", "--health", "h", "--probe", "p")
        self._cli("shippable")
        r = self._cli("ship", "--deploy-id", "d1", "--rollback", "rb")
        self.assertEqual(r.returncode, 0, r.stderr)      # allow-fail was explicit -> ships

    def test_ship_gate_blocks_tampered_nonzero_exit(self):
        """A test-results artifact showing a plain non-zero exit (no reason) can't reach a token."""
        self._to_implemented()
        self._cli("test", "--cmd", "t", "--exit", "0")
        self._cli("review", "--summary", "s", "--unresolved", "0")
        self._cli("verify", "--built", "b", "--health", "h", "--probe", "p")
        self._cli("shippable")
        # simulate a stale/failing artifact (e.g. re-recorded evidence) without allow-fail
        p = os.path.join(self.tmp, ".zaude", "artifacts", "test-results.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"cmd": "t", "exit": 1, "attested_by": "driver"}, f)
        r = self._cli("ship", "--deploy-id", "d1", "--rollback", "rb")
        self.assertEqual(r.returncode, 3)
        self.assertIn("non-zero", r.stderr)


class OnboardModeFlipTests(CliCase):
    """ZI-006: re-running onboard APPLIES the requested mode; init --force keeps the slug."""

    def _marker(self):
        with open(os.path.join(self.tmp, ".zaude", "project.json"), encoding="utf-8") as f:
            return json.load(f)

    def test_onboard_rerun_flips_shadow_to_enforce(self):
        self._cli("onboard", "--slug", "proj", "--text", "x", "--mode", "shadow")
        self.assertEqual(self._marker()["enforcement_mode"], "shadow")
        r = self._cli("onboard", "--slug", "proj", "--text", "x", "--mode", "enforce")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self._marker()["enforcement_mode"], "enforce")
        self.assertIn("mode=enforce", r.stdout)          # echo is the APPLIED mode
        self.assertEqual(self._marker()["slug"], "proj")  # nothing else lost

    def test_onboard_rerun_echoes_real_mode_not_requested(self):
        """The echoed mode is read back from the marker, so it can never confirm a phantom flip."""
        self._cli("onboard", "--slug", "proj", "--text", "x", "--mode", "enforce")
        r = self._cli("onboard", "--slug", "proj", "--text", "x", "--mode", "shadow")
        self.assertEqual(self._marker()["enforcement_mode"], "shadow")
        self.assertIn("mode=shadow", r.stdout)

    def test_init_force_preserves_slug(self):
        self._cli("onboard", "--slug", "myslug", "--text", "x", "--mode", "shadow")
        r = self._cli("init", "--force", "--text", "x", "--mode", "enforce")
        self.assertEqual(r.returncode, 0, r.stderr)
        m = self._marker()
        self.assertEqual(m["enforcement_mode"], "enforce")
        self.assertEqual(m.get("slug"), "myslug")

    def test_onboard_rerun_without_mode_never_flips(self):
        """Panel round-2 (lens M): a routine re-onboard with no --mode must not silently flip a
        deliberately-shadow project to enforce."""
        self._cli("onboard", "--slug", "proj", "--text", "x", "--mode", "shadow")
        r = self._cli("onboard", "--slug", "proj", "--text", "x")     # no --mode
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self._marker()["enforcement_mode"], "shadow")
        self.assertIn("mode=shadow", r.stdout)

    def test_onboard_refuses_broken_marker(self):
        """Panel round-2 (lens HIGH): a present-but-corrupt marker must REFUSE, never be silently
        replaced by the fresh-scaffold branch (it is tamper evidence + the hook fails closed on it)."""
        self._cli("onboard", "--slug", "proj", "--text", "x")
        mp = os.path.join(self.tmp, ".zaude", "project.json")
        with open(mp, "w", encoding="utf-8") as f:
            f.write("{not json")
        r = self._cli("onboard", "--slug", "proj", "--text", "x", "--mode", "enforce")
        self.assertEqual(r.returncode, 3)
        self.assertIn("unreadable", r.stderr)
        with open(mp, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{not json")                   # evidence untouched

    def test_mode_flip_appends_signed_mode_change_row(self):
        """Panel round-2 (kimi M + lens M): the flip is auditable in the signed trace."""
        self._cli("onboard", "--slug", "proj", "--text", "x", "--mode", "shadow")
        self._cli("onboard", "--slug", "proj", "--text", "x", "--mode", "enforce")
        tp = os.path.join(self.tmp, ".zaude", "trace.jsonl")
        rows = [json.loads(l) for l in open(tp, encoding="utf-8") if l.strip()]
        mc = [r for r in rows if r.get("kind") == "mode_change"]
        self.assertEqual(len(mc), 1)
        self.assertEqual((mc[0]["from"], mc[0]["to"]), ("shadow", "enforce"))
        # and the trace still verifies + replays after the unknown-kind row
        v = self._cli("trace-verify")
        self.assertEqual(v.returncode, 0, v.stdout + v.stderr)


class RouterFlowTests(TmpCase):
    """ZI-007: adaptive-flow language routes; flow-finish stays confirm-gated."""

    def test_audit_language_routes_to_flow(self):
        r = router.route("run an audit of the auth module", "Closed")
        self.assertEqual(r["command"], "flow")
        self.assertEqual(r["mode"], "propose")

    def test_research_language_routes_to_flow(self):
        r = router.route("start research on caching strategies", "Closed")
        self.assertEqual(r["command"], "flow")

    def test_flow_finish_is_confirm_and_never_auto(self):
        r = router.route("finish the flow", "Reviewed")
        self.assertEqual(r["command"], "flow-finish")
        self.assertEqual(r["mode"], "confirm")

    def test_flow_finish_needs_destructive_verb(self):
        # no destructive verb present -> the destructive route must not win
        r = router.route("the flow is looking good", "Reviewed")
        self.assertNotEqual((r or {}).get("command"), "flow-finish")

    def test_generic_read_phrases_do_not_misroute_to_flow(self):
        """Panel round-2 (lens M): 'look into'/'dig into' were dropped — a read-shaped request
        must not open a mutating flow."""
        r = router.route("look into the backlog", "Closed")
        self.assertNotEqual((r or {}).get("command"), "flow")
        r2 = router.route("dig into the trace", "Closed")
        self.assertNotEqual((r2 or {}).get("command"), "flow")


class BoardLiveStatusTests(CliCase):
    """ZI-008: `zaude board` shows the item's real sub-trace state, not the stale pm status."""

    def test_board_shows_subtrace_state(self):
        self._cli("onboard", "--slug", "proj", "--text", "x")
        self._cli("pm-add", "--note", "an idea")
        self._cli("promote", "--intake", "ZI-001", "--title", "Feature A", "--story", "as a user")
        board1 = self._cli("board").stdout
        self.assertIn("<Backlog>", board1)               # no sub-trace yet -> stored status
        # find the promoted id from the board output
        wid = [t for t in board1.split() if t.startswith("ZA-")][0]
        self._cli("item-activate", "--id", wid)
        self._cli("--item", wid, "flow", "--type", "bugfix", "--note", "n")
        board2 = self._cli("board").stdout
        self.assertIn("<Approved>", board2)              # live sub-trace state shown
        self.assertNotIn("<Backlog>", board2)


if __name__ == "__main__":
    unittest.main()
