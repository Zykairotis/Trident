from utils.occlusion import check_occlusion


def test_check_occlusion_uses_cached_hyprland_state():
    monitors = [{"width": 1920, "height": 1080, "activeWorkspace": {"id": 2}}]
    clients = [
        {"mapped": True, "workspace": {"id": 2}, "at": [0, 1050], "size": [400, 30]},
        {"mapped": True, "workspace": {"id": 3}, "at": [0, 0], "size": [1920, 1080]},
    ]

    assert check_occlusion(("bottom", 40), clients, monitors, 2)
    assert not check_occlusion(("top", 40), clients, monitors, 2)
