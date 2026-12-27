"""精简工具说明：默认关闭；打开后只换对外声明，不影响真正能传的参数。"""

import pytest

import slim_tools


@pytest.fixture
def server_tools():
    import server

    names = [spec["name"] for spec in slim_tools._SLIM_TOOLS]
    tools = {name: server.mcp._tool_manager.get_tool(name) for name in names}
    saved = {name: (tool.description, tool.parameters) for name, tool in tools.items()}
    yield server.mcp, tools, saved
    for name, tool in tools.items():
        tool.description, tool.parameters = saved[name]


def test_off_by_default_leaves_every_tool_untouched(server_tools, monkeypatch):
    mcp, tools, saved = server_tools
    monkeypatch.delenv("OMBRE_SLIM_TOOLS", raising=False)
    assert slim_tools.apply_slim_tools(mcp) == 0
    for name, tool in tools.items():
        assert (tool.description, tool.parameters) == saved[name]


def test_enabled_replaces_only_the_advertised_text(server_tools, monkeypatch):
    mcp, tools, saved = server_tools
    monkeypatch.setenv("OMBRE_SLIM_TOOLS", "true")
    fields = {name: set(tool.fn_metadata.arg_model.model_fields) for name, tool in tools.items()}
    assert slim_tools.apply_slim_tools(mcp) == len(tools)
    for name, tool in tools.items():
        assert len(tool.description) < len(saved[name][0])
        assert set(tool.parameters["properties"]) <= fields[name]
        assert set(tool.fn_metadata.arg_model.model_fields) == fields[name]


def test_required_arguments_match_the_original(server_tools, monkeypatch):
    mcp, tools, saved = server_tools
    monkeypatch.setenv("OMBRE_SLIM_TOOLS", "true")
    slim_tools.apply_slim_tools(mcp)
    for name, tool in tools.items():
        assert set(tool.parameters.get("required", [])) == set(saved[name][1].get("required", []))
