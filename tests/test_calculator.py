def test_yoy():
    from agent.tools.calculator import yoy
    assert yoy(200, 100) == 100.0
