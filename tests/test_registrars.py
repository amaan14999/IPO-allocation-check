"""Unit tests for KFin & MUFG registrar parsing, registry, and polling loop."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from selenium.common.exceptions import NoAlertPresentException, NoSuchElementException
from selenium.webdriver.common.by import By

import ipo_allotment
from registrars import (
    AllotmentRecord,
    KFinRegistrar,
    MUFGRegistrar,
    PollResult,
    get_registrars,
    normalize_registrar,
)
from registrars.mufg import parse_mufg_table_rows


class TestRegistrarRegistry(unittest.TestCase):
    def test_normalize_aliases(self) -> None:
        self.assertEqual(normalize_registrar(None), "auto")
        self.assertEqual(normalize_registrar(""), "auto")
        self.assertEqual(normalize_registrar("AUTO"), "auto")
        self.assertEqual(normalize_registrar("kfin"), "kfin")
        self.assertEqual(normalize_registrar("KFintech"), "kfin")
        self.assertEqual(normalize_registrar("mufg"), "mufg")
        self.assertEqual(normalize_registrar("MUFG-Intime"), "mufg")
        self.assertEqual(normalize_registrar("linkintime"), "mufg")

    def test_normalize_invalid(self) -> None:
        with self.assertRaises(ValueError):
            normalize_registrar("unknown-registrar")

    def test_get_registrars(self) -> None:
        auto_regs = get_registrars("auto")
        self.assertEqual([type(r) for r in auto_regs], [KFinRegistrar, MUFGRegistrar])

        mufg_regs = get_registrars("mufg")
        self.assertEqual([type(r) for r in mufg_regs], [MUFGRegistrar])

        kfin_regs = get_registrars("kfin")
        self.assertEqual([type(r) for r in kfin_regs], [KFinRegistrar])


class TestMUFGTableParsing(unittest.TestCase):
    def test_parse_live_mufg_not_allotted_table(self) -> None:
        rows = [
            ["Sole / 1st Applicant", "KAILASH SHARMA"],
            ["Securities applied", "35", "Cut off Price", "425"],
            ["Securities Allotted", "0", "Amount Adjusted", "0"],
            ["*Application bidded but amount not blocked"],
        ]
        rec = parse_mufg_table_rows("Application Details - Retail", rows)
        self.assertEqual(rec.category, "Retail")
        self.assertEqual(rec.applicant_name, "KAILASH SHARMA")
        self.assertEqual(rec.applied, 35)
        self.assertEqual(rec.allotted, 0)
        self.assertEqual(rec.raw_data["Cut off Price"], "425")
        self.assertEqual(rec.raw_data["Amount Adjusted"], "0")
        self.assertEqual(rec.note, "*Application bidded but amount not blocked")

    def test_parse_allotted_with_commas(self) -> None:
        rows = [
            ["Sole / 1st Applicant", "JANE DOE"],
            ["Securities applied", "1,500", "Cut off Price", "120"],
            ["Securities Allotted", "1,250", "Amount Adjusted", "150,000"],
        ]
        rec = parse_mufg_table_rows("Application Details - HNI", rows)
        self.assertEqual(rec.category, "HNI")
        self.assertEqual(rec.applicant_name, "JANE DOE")
        self.assertEqual(rec.applied, 1500)
        self.assertEqual(rec.allotted, 1250)
        self.assertEqual(rec.note, "")


class _FakeElement:
    def __init__(self, text: str = "", displayed: bool = True, children=None) -> None:
        self.text = text
        self._displayed = displayed
        self._children = children or {}
        self.clicked = False

    def is_displayed(self) -> bool:
        return self._displayed

    def click(self) -> None:
        self.clicked = True

    def find_element(self, by, value):
        items = self._children.get((by, value), [])
        if not items:
            raise NoSuchElementException(f"No element for {(by, value)}")
        return items[0]

    def find_elements(self, by, value):
        return list(self._children.get((by, value), []))


class TestMUFGReadResult(unittest.TestCase):
    def test_read_result_dialog_no_record_found(self) -> None:
        lbl = _FakeElement(text="No Record Found!!")
        dlg = _FakeElement(
            displayed=True, children={(By.ID, "lblMessage"): [lbl]}
        )
        ok_btn = _FakeElement(text="Ok", displayed=True)

        driver = MagicMock()
        type(driver.switch_to).alert = property(
            lambda _self: (_ for _ in ()).throw(NoAlertPresentException())
        )

        def fake_find_elements(by, value):
            if (by, value) == MUFGRegistrar.RESULT_TABLES:
                return []
            if (by, value) == MUFGRegistrar.DIALOG_CONTAINER:
                return [dlg]
            if (by, value) == MUFGRegistrar.DIALOG_OK_BUTTON:
                return [ok_btn]
            return []

        driver.find_elements.side_effect = fake_find_elements

        reg = MUFGRegistrar(logger=lambda _m: None)
        records, msg = reg.read_result(driver, timeout=2)
        self.assertEqual(records, [])
        self.assertEqual(msg, "No Record Found!!")
        self.assertTrue(ok_btn.clicked)

    def test_read_result_multiple_tables(self) -> None:
        def make_table(name: str, applied: str, allotted: str) -> _FakeElement:
            header = _FakeElement(text="Application Details - Retail")
            tr1 = _FakeElement(
                children={
                    (By.TAG_NAME, "td"): [
                        _FakeElement("Sole / 1st Applicant"),
                        _FakeElement(name),
                    ]
                }
            )
            tr2 = _FakeElement(
                children={
                    (By.TAG_NAME, "td"): [
                        _FakeElement("Securities applied"),
                        _FakeElement(applied),
                        _FakeElement("Cut off Price"),
                        _FakeElement("425"),
                    ]
                }
            )
            tr3 = _FakeElement(
                children={
                    (By.TAG_NAME, "td"): [
                        _FakeElement("Securities Allotted"),
                        _FakeElement(allotted),
                        _FakeElement("Amount Adjusted"),
                        _FakeElement("0"),
                    ]
                }
            )
            return _FakeElement(
                children={
                    (By.CSS_SELECTOR, "tr.heading_table th"): [header],
                    (By.TAG_NAME, "tr"): [tr1, tr2, tr3],
                }
            )

        tables = [
            make_table("ALICE", "35", "0"),
            make_table("ALICE", "35", "35"),
        ]

        driver = MagicMock()
        type(driver.switch_to).alert = property(
            lambda _self: (_ for _ in ()).throw(NoAlertPresentException())
        )
        driver.find_elements.side_effect = lambda by, val: (
            tables if (by, val) == MUFGRegistrar.RESULT_TABLES else []
        )

        reg = MUFGRegistrar(logger=lambda _m: None)
        records, msg = reg.read_result(driver, timeout=2)
        self.assertEqual(msg, "")
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0].allotted, 0)
        self.assertEqual(records[1].allotted, 35)


class TestPollingLoopAndFormatting(unittest.TestCase):
    def test_auto_mode_falls_through_kfin_to_mufg(self) -> None:
        kfin = MagicMock()
        kfin.name = "KFintech"
        kfin.url = KFinRegistrar.url
        kfin.check_allotment.return_value = PollResult(
            registrar="KFintech",
            company_found=False,
            message='"CARLSBERG" not listed yet on KFintech.',
        )

        mufg = MagicMock()
        mufg.name = "MUFG Intime"
        mufg.url = MUFGRegistrar.url
        mufg.check_allotment.return_value = PollResult(
            registrar="MUFG Intime",
            company_found=True,
            matched_company="Carlsberg India Limited - IPO",
            records=[
                AllotmentRecord(
                    applicant_name="TEST USER",
                    allotted=35,
                    applied=35,
                    category="Retail",
                    raw_data={"Securities Allotted": "35"},
                )
            ],
        )

        res = ipo_allotment.run_polling_loop(
            driver=MagicMock(),
            registrars=[kfin, mufg],
            company_prefix="CARLSBERG",
            pan="ZZZZZ9999Z",
            poll_interval=1,
            max_polls=2,
        )
        self.assertIsNotNone(res)
        self.assertEqual(res.registrar, "MUFG Intime")
        kfin.check_allotment.assert_called_once()
        mufg.check_allotment.assert_called_once()

    def test_format_record_summary(self) -> None:
        rec = AllotmentRecord(
            applicant_name="TEST USER",
            allotted=35,
            applied=70,
            category="Retail",
        )
        line = ipo_allotment.format_record_summary(
            "MUFG Intime", "Carlsberg India Limited - IPO", rec
        )
        self.assertIn("ALLOTTED", line)
        self.assertIn("MUFG Intime", line)
        self.assertIn("35 / 70 shares", line)

    def test_resolve_config_cli_overrides(self) -> None:
        cfg = ipo_allotment.resolve_config(
            [
                "--registrar",
                "linkintime",
                "--company",
                "CARLSBERG",
                "--pan",
                "ZZZZZ9999Z",
                "--once",
                "--headless",
            ]
        )
        self.assertEqual(cfg.registrar, "mufg")
        self.assertEqual(cfg.company, "CARLSBERG")
        self.assertEqual(cfg.pan, "ZZZZZ9999Z")
        self.assertEqual(cfg.max_polls, 1)
        self.assertTrue(cfg.headless)


if __name__ == "__main__":
    unittest.main()
