from macrotool import i18n
from macrotool.core.model import Step


def test_chinese_translation_and_formatting():
    previous = i18n.current_language()
    try:
        i18n.set_language("zh")
        assert i18n.tr("Ready") == "就绪"
        assert i18n.tr("Key") == "按键"
        assert i18n.tr("Playing  ·  loop {loop:,}{total}  ·  {elapsed}", loop=2, total="", elapsed="0:10") == (
            "播放中  · 第 2 轮  ·  0:10"
        )
    finally:
        i18n.set_language(previous)


def test_english_falls_back_to_source():
    previous = i18n.current_language()
    try:
        i18n.set_language("en")
        assert i18n.tr("Ready") == "Ready"
        assert i18n.tr("About {name}", name="x") == "About x"
    finally:
        i18n.set_language(previous)


def test_language_change_notifies_subscribers():
    previous = i18n.current_language()
    calls = []

    def listener(code):
        calls.append(code)

    i18n.subscribe(listener)
    try:
        i18n.set_language("zh")
        i18n.set_language("en")
    finally:
        i18n.set_language(previous)
    assert "zh" in calls and "en" in calls


def test_unknown_language_falls_back_to_chinese():
    assert i18n.normalize_language("fr") == "zh"
    assert i18n.normalize_language("zh-Hans") == "zh"
    assert i18n.normalize_language("en_US") == "en"


def test_step_description_follows_language():
    previous = i18n.current_language()
    try:
        step = Step("click", x=1, y=2, clicks=2, button="right")
        i18n.set_language("en")
        assert step.describe()[0] == "Right double-click"
        i18n.set_language("zh")
        assert step.describe()[0] == "右键双击"
        assert Step("click").describe()[1] == "指针"
    finally:
        i18n.set_language(previous)


def test_validation_error_translation():
    previous = i18n.current_language()
    try:
        i18n.set_language("zh")
        assert i18n.tr_error("text: nothing to type") == "文本：没有可输入的内容"
        assert i18n.tr_error("some unknown error") == "some unknown error"
    finally:
        i18n.set_language(previous)


def test_catalog_files_are_packaged():
    from importlib import resources

    base = resources.files("macrotool.locales")
    assert base.joinpath("zh.json").is_file()
    assert base.joinpath("en.json").is_file()


def test_catalogs_have_the_same_keys():
    import json
    from importlib import resources

    base = resources.files("macrotool.locales")
    zh = json.loads(base.joinpath("zh.json").read_text("utf-8"))
    en = json.loads(base.joinpath("en.json").read_text("utf-8"))
    for section in ("ui", "errors", "error_prefixes"):
        assert set(zh[section]) == set(en[section]), section
    assert zh["meta"]["name"] == "中文"
    assert en["meta"]["name"] == "English"


def test_missing_key_falls_back_to_english(monkeypatch):
    previous = i18n.current_language()
    try:
        i18n._catalogs["zh"] = {
            "meta": {"code": "zh", "name": "中文"},
            "ui": {},
            "errors": {},
            "error_prefixes": {},
        }
        i18n._catalogs["en"] = {
            "meta": {"code": "en", "name": "English"},
            "ui": {"English only": "English only"},
            "errors": {},
            "error_prefixes": {},
        }
        i18n.set_language("zh")
        assert i18n.tr("English only") == "English only"
    finally:
        i18n.set_language(previous)
        i18n.reload_catalogs()


def test_broken_catalog_does_not_crash(monkeypatch, tmp_path):
    import json
    import pathlib

    (tmp_path / "en.json").write_text(
        json.dumps({"meta": {"code": "en", "name": "English", "order": 1}, "ui": {"Ready": "Ready"}}),
        encoding="utf-8",
    )
    (tmp_path / "zh.json").write_text("{ not json", encoding="utf-8")
    monkeypatch.setattr(i18n.resources, "files", lambda package: pathlib.Path(tmp_path))
    previous = i18n.current_language()
    try:
        i18n.reload_catalogs()
        i18n.set_language("zh")
        assert i18n.tr("Ready") == "Ready"
    finally:
        i18n.set_language(previous)
        i18n.reload_catalogs()
