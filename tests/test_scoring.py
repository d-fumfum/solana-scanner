
from risk import *
def test_liq():
    assert s_liq(49_999) == 0
    assert s_liq(50_000) >= 0
    assert s_liq(200_000) == 20
def test_vol5():
    assert s_vol5(18_999) == 0
    assert s_vol5(80_000) == 20
def test_vol15():
    assert s_vol15(200_000) == 20
def test_mcfdv():
    assert s_mcfdv(400_000) == 0
    assert s_mcfdv(1_500_000) == 20
def test_top1():
    assert s_top1(3.0) == 0
    assert s_top1(0.0) == 20
def test_auth():
    assert s_auth(True, True) == 20
    assert s_auth(True, False) == 0
def test_impact():
    assert s_impact(0.9) == 20
    assert s_impact(4.9) > 0
def test_flow():
    assert s_flow(0,0,50000) == 0
    assert s_flow(60,40,50000) > 0
def test_momentum():
    assert s_momentum(100,15,25) == 20
def test_meta():
    assert s_meta_immutable(True) == 20
def test_lp():
    assert s_lp_safety(True, False, True, 1.0, 5.0) == 20
    assert s_lp_safety(False, True, False, 10.0, 5.0) == 0
def test_total():
    comps = {"a":20,"b":20,"c":20,"d":20,"e":20,"f":20,"g":20,"h":20,"i":20,"j":20,"k":20}
    assert total_score(comps) == 100
