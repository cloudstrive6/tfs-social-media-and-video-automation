from tfs import config


def test_creative_choices_only_in_video_roles(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "data_dir", lambda: tmp_path)
    marker = "Per-video creative selection v1"
    for name in ("scriptwriter", "hook_master", "mixed_designer", "scene_designer", "atlas_designer", "city_designer"):
        if name == "city_designer" and not (config.ROOT / "prompts/v2/city_designer.md").exists():
            continue
        prompt = config.load_prompt(name)
        assert prompt.count(marker) == 1
        assert "compare two" in prompt.lower()
        assert "Keep this comparison internal" in prompt
    for name in ("fact_checker", "researcher", "visual_qa", "mixed_plan_checker", "audience_panel"):
        assert marker not in config.load_prompt(name)
