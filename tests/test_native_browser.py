def test_native_browser_and_desktop_bridge_imports_without_starting_gui():
    from openworld.desktop import BRIDGE_API_METHODS
    from openworld.native_browser import INSPECT_SCRIPT, NativeBrowserWidget

    assert NativeBrowserWidget is not None
    assert "forms_detail" in INSPECT_SCRIPT
    assert "visible_inputs" in INSPECT_SCRIPT
    assert "submit_job" in BRIDGE_API_METHODS
    assert "case" in BRIDGE_API_METHODS
    assert "browser_interact" not in BRIDGE_API_METHODS
    assert "browser_click" not in BRIDGE_API_METHODS
