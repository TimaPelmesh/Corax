from app.fleet_events import cartridge_replacements, hardware_summaries, new_software_summary


class _Supply:
    def __init__(self, name: str, level: int | None) -> None:
        self.name = name
        self.level_percent = level


def test_first_software_report_is_not_an_install():
    assert new_software_summary(set(), {"Chrome", "Office"}) is None


def test_new_software_names_only_the_additions():
    text = new_software_summary({"Chrome", "Office"}, {"chrome", "7-Zip", "Git"})
    assert text is not None
    assert "7-Zip" in text
    assert "Git" in text
    assert "Chrome" not in text


def test_hardware_ignores_same_numbers_and_empty():
    assert hardware_summaries(old_cpu="i5", new_cpu="i5", old_ram=16, new_ram="16.0", old_gpu="", new_gpu="RTX") == []
    lines = hardware_summaries(old_cpu="i5", new_cpu="i7", old_ram=8, new_ram=16, old_gpu="UHD", new_gpu="UHD")
    assert len(lines) == 2
    assert lines[0].startswith("Процессор")
    assert lines[1].startswith("ОЗУ")


def test_cartridge_needs_a_real_jump():
    old = '[{"name": "Black", "level_percent": 10}, {"name": "Cyan", "level_percent": 40}]'
    lines = cartridge_replacements(old, [_Supply("Black", 90), _Supply("Cyan", 50), _Supply("Yellow", 80)])
    assert lines == ["Картридж Black: 10% → 90%"]
