from dataclasses import replace
from pathlib import Path
from queue import Queue

import pytest

from furdlp.axis import AxisStopped, commission, simulated_axis
from furdlp.motion import MotionError
from furdlp.profile import load_profile
from furdlp.runtime import check_host


def test_axis_cannot_substitute_for_print_authorization(monkeypatch):
    p = load_profile(Path(__file__).resolve().parents[1]/"profiles/pi5.example.json")
    monkeypatch.setattr("furdlp.runtime.platform.system",lambda:"Linux")
    monkeypatch.setattr("furdlp.runtime.board_name",lambda:"Raspberry Pi 5 Model B")
    with pytest.raises(ValueError,match="axis_test_confirmed"):
        check_host(p,home=False,axis_only=True)
    p = replace(p,axis_test_confirmed=True)
    with pytest.raises(ValueError,match="步数"):
        check_host(p,home=False,axis_only=True)
    p = replace(p,steps_per_mm=400)
    check_host(p,home=False,axis_only=True)
    with pytest.raises(ValueError,match="标定"):
        check_host(p,home=False)


def test_gate_and_jobs_forbidden_even_when_homed():
    m=simulated_axis()
    m.initialize()
    m.set_zero_here()
    with pytest.raises(MotionError,match="禁止开光"):
        m.gate(True)
    assert not m.lit
    with pytest.raises(MotionError,match="独立试轴"):
        m.move_to(1,30)
    m.close()


def test_session_double_seek_and_sequence_numbers(monkeypatch):
    axis=simulated_axis()
    rail=axis.pins
    phases=[]
    original=rail.send

    def send(*args):
        hit=original(*args)
        phases.append((hit,rail.z))
        return hit

    rail.send=send
    commands=Queue()
    for item in [(0,.5),(0,-2),(1,-.05),(2,"home")]:
        commands.put(item)
    events=[]
    assert commission(axis,commands,events.append,lambda:False)=="homed"
    assert [e[2] for e in events]==[0,200,180]
    assert phases==[(False,200),(False,180),(True,-3200),(False,-2400),(True,-3200),(False,0)]
    assert not axis.enabled and not axis.lit and axis.pins is None


@pytest.mark.parametrize("value",[True,"zero","expose",1,2.01,float("nan")])
def test_session_only_accepts_bounded_jogs(value):
    axis=simulated_axis()
    commands=Queue()
    commands.put((0,value))
    with pytest.raises(ValueError,match="非法"):
        commission(axis,commands,lambda item:None,lambda:False)
    assert not axis.enabled and not axis.lit


def test_no_init_if_cancelled():
    axis=simulated_axis()
    with pytest.raises(AxisStopped):
        commission(axis,Queue(),lambda item:None,lambda:True)
    assert axis.pins is None and not axis.enabled
