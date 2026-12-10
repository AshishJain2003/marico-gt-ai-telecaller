"""The scenario runner + assertions work end to end (fake LLM)."""
from tests.fakes import ScriptedLLM, text, tool
from tests.sim.run_scripted import SCEN, run_one


async def test_runner_cs02_pass():
    responses = [
        [tool("verify_identity", speaker_role="owner", note=""),
         tool("schedule_callback", iso_datetime="2026-11-20T17:15:00+05:30", reason="busy", requested_text="5 baje ke baad")],
        [text("Bilkul ji, shaam 5:15 baje call karungi."), tool("end_call", outcome="CALLBACK_SCHEDULED", summary="busy")],
        [text("Dhanyavaad!")],
    ]
    r = await run_one("CS02", SCEN["CS02"], llm_factory=lambda: ScriptedLLM(responses))
    assert r["passed"], r["checks"]


async def test_runner_detects_failure():
    responses = [[tool("verify_identity", speaker_role="owner", note="")], [text("Ji, kya chahiye?")],
                 [text("Theek hai.")], [text("Ok.")]]
    r = await run_one("CS02", SCEN["CS02"], llm_factory=lambda: ScriptedLLM(responses))
    assert not r["passed"] and not r["checks"]["callback_at_or_after"]["ok"]


def test_all_scenarios_use_known_assertions():
    from tests.sim.assertions import check
    known = set()
    import inspect, re
    from tests.sim import assertions
    known = set(re.findall(r'name == "(\w+)"', inspect.getsource(assertions)))
    for sid, spec in SCEN.items():
        assert set(spec["expect"]) <= known, (sid, set(spec["expect"]) - known)
