from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import Workbook
from scripts.recommendation_pilot.portfolio_owner import HEADER, read_owner_workbook, review_table
from taiko_bot.portfolio.acceptance import digest
from test_p2_composition import inputs


class SavedWorkbookTests(unittest.TestCase):
    def test_removed_document_id_rebinds_only_to_exact_issued_content(self):
        _,_,archive,_=inputs()
        rows=list(review_table(archive))
        book=Workbook()
        sheet=book.active
        sheet.title='Owner Acceptance'
        sheet.append(HEADER)
        for _,fields in rows:
            sheet.append([*fields,'PENDING',None])
        specialist=book.create_sheet('Specialized Training')
        specialist.append(['训练依据','已验证区段'])
        book.properties.identifier=digest([key for key,_ in rows])
        with TemporaryDirectory() as work:
            temp=Path(work)
            issued,submitted=temp/'issued.xlsx',temp/'edited.xlsx'
            book.save(issued)
            book.properties.identifier=None
            sheet['I2']='ACCEPT'
            book.save(submitted)
            result=read_owner_workbook(archive,submitted,template=issued)
            self.assertEqual(result['verdicts'][rows[0][0]],'ACCEPT')
            specialist['B1']='换成其他依据'
            book.save(submitted)
            with self.assertRaises(ValueError):
                read_owner_workbook(archive,submitted,template=issued)
