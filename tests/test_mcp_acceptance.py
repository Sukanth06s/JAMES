"""
Acceptance tests for JAMES MCP Server (Tests 1-6 + health + description formatting).
Runs 100% locally in an isolated temporary user namespace without GROQ_API_KEY or Supabase.
"""

import os
import shutil
import sys

os.environ["GROQ_API_KEY"] = ""
os.environ["DATABASE_URL"] = ""
os.environ["JAMES_USER_ID"] = "mcp_acceptance_test"

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import mcp_server  # noqa: E402


def _cleanup():
    shutil.rmtree(os.path.join(ROOT, "memory", "users", "mcp_acceptance_test"), ignore_errors=True)


def run_acceptance_tests():
    _cleanup()
    try:
        # 0. Check docstrings have no leading blank line & james_health works
        for fn in (
            mcp_server.james_recall,
            mcp_server.james_remember,
            mcp_server.james_confirm_episode,
            mcp_server.james_list_episodes,
            mcp_server.james_health,
        ):
            doc = fn.__doc__ or ""
            assert doc and not doc.startswith("\n") and not doc.startswith(" "), f"Bad docstring start on {fn.__name__}"

        h = mcp_server.james_health()
        assert h["status"] == "ok" and h["counts"]["episodes"] == 0, h

        # 1. Build an IndiGo episode with Pawan & Suraj, then remove Suraj & add Vijay
        mcp_server.james_remember(
            text="Starting IndiGo stock price tracking college project with teammates Pawan and Suraj.",
            topics=["indigo", "stock-tracking", "college-project"],
            entities=["IndiGo", "Pawan", "Suraj"],
            intent="goal",
        )
        mcp_server.james_remember(
            text="IndiGo stock tracking window is Dec 8 to Dec 21 with daily NSE closing prices.",
            topics=["indigo", "stock-tracking", "college-project"],
            entities=["IndiGo", "Pawan", "Suraj"],
            intent="statement",
        )
        r_upd = mcp_server.james_remember(
            text="Suraj is removed from the IndiGo project and Vijay is added with Pawan.",
            topics=["indigo", "stock-tracking", "college-project"],
            entities=["IndiGo", "Pawan", "Vijay"],
            remove_entities=["Suraj"],
            intent="update",
        )
        assert r_upd["status"] in ("matched", "promoted"), r_upd
        assert "Suraj" in (r_upd["past_participants"] or []), r_upd
        assert "Suraj" not in (r_upd["active_participants"] or []), r_upd
        assert "Vijay" in (r_upd["active_participants"] or []), r_upd
        assert "next_step" in r_upd, r_upd

        # 6. list_episodes shows active_participants and past_participants
        eps = mcp_server.james_list_episodes()
        assert len(eps) >= 1
        indigo_ep = next(e for e in eps if "indigo" in " ".join(e["topics"]).lower())
        assert "Suraj" in indigo_ep["past_participants"]
        assert "Suraj" not in indigo_ep["active_participants"]

        # 5. Recall with include_history=True flags superseded observation
        rec = mcp_server.james_recall(query="Who is on my IndiGo project?", include_history=True)
        assert "[SUPERSEDED" in rec["context"], rec["context"]

        # 4. Removal wording with empty remove_entities produces a warning
        r_warn = mcp_server.james_remember(
            text="Pawan left the IndiGo project today.",
            topics=["indigo", "stock-tracking"],
            entities=["IndiGo"],
            remove_entities=[],
            intent="update",
        )
        assert len(r_warn["warnings"]) >= 1, r_warn

        # 3. Drones observation sharing only "Vijay" with Robotics episode is NOT auto-matched
        mcp_server.james_remember(
            text="Building a robotics arm kinematics controller with Vijay.",
            topics=["robotics", "kinematics"],
            entities=["Vijay"],
            intent="goal",
        )
        mcp_server.james_remember(
            text="Testing inverse kinematics PID tuning for the robotics arm with Vijay.",
            topics=["robotics", "kinematics"],
            entities=["Vijay"],
            intent="statement",
        )
        r_drone = mcp_server.james_remember(
            text="Designing an autonomous drone waypoint mission with Vijay.",
            topics=["autonomous-drones", "uav"],
            entities=["Vijay"],
            intent="goal",
        )
        assert r_drone["status"] != "matched", f"Drones should NOT auto-match Robotics: {r_drone}"

        # 2. Swap of two people between Alpha and Beta projects (2 calls)
        for txt in (
            "Project Alpha backend API sprint with Alice.",
            "Project Alpha database schema design with Alice.",
        ):
            mcp_server.james_remember(text=txt, topics=["project-alpha", "backend"], entities=["Alpha", "Alice"])
        for txt in (
            "Project Beta mobile UI design with Bob.",
            "Project Beta Flutter navigation with Bob.",
        ):
            mcp_server.james_remember(text=txt, topics=["project-beta", "mobile"], entities=["Beta", "Bob"])

        s1 = mcp_server.james_remember(
            text="Alice left Project Alpha and Bob joined Project Alpha.",
            topics=["project-alpha", "backend"],
            entities=["Alpha", "Bob"],
            remove_entities=["Alice"],
            intent="update",
        )
        s2 = mcp_server.james_remember(
            text="Bob left Project Beta and Alice joined Project Beta.",
            topics=["project-beta", "mobile"],
            entities=["Beta", "Alice"],
            remove_entities=["Bob"],
            intent="update",
        )
        assert "Alice" in (s1["past_participants"] or []) and "Bob" in (s1["active_participants"] or []), s1
        assert "Bob" in (s2["past_participants"] or []) and "Alice" in (s2["active_participants"] or []), s2

        print("ALL_6_ACCEPTANCE_TESTS_PASSED")
    finally:
        _cleanup()


if __name__ == "__main__":
    run_acceptance_tests()
