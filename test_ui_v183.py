"""Exercise the actual month-only popup, including a leap year."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from pathlib import Path
import tempfile
from unittest.mock import patch
from PySide6.QtCore import QDate, QLocale, QSettings, Qt, QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QTableView
from app import Window, Report, PEOPLE

def main():
    qt=QApplication([])
    qt.setStyle('Fusion')
    QLocale.setDefault(QLocale('ru_RU'))
    with tempfile.TemporaryDirectory() as td, patch('app.QSettings',return_value=QSettings(str(Path(td)/'ui.ini'),QSettings.Format.IniFormat)):
        w=Window()
        for year,month,last in [(2027,1,31),(2027,2,28),(2028,2,29),(2027,5,31)]:
            w.r=Report(':memory:',(PEOPLE[0],month,year,'140'))
            field=w.date_field(QDate(year,month,1).toPython())
            field.resize(240,40)
            field.show()
            QTest.qWait(20)
            cal=field.calendarWidget()
            QTest.mouseClick(field,Qt.MouseButton.LeftButton,pos=QPoint(field.width()-10,20))
            QTest.qWait(60)
            assert cal.isVisible() and not cal.isNavigationBarVisible()
            assert cal.minimumDate()==QDate(year,month,1) and cal.maximumDate()==QDate(year,month,last)
            assert (cal.yearShown(),cal.monthShown())==(year,month)
            if os.environ.get('CALENDAR_SHOTS'):
                cal.grab().save(str(Path(os.environ['CALENDAR_SHOTS'])/f'{year}-{month}.png'))
            view=cal.findChild(QTableView)
            model=view.model()
            choices=[model.index(i,j) for i in range(1,model.rowCount()) for j in range(model.columnCount()) if str(model.index(i,j).data())==str(last)]
            pos=view.visualRect(choices[-1]).center()
            QTest.mouseClick(view.viewport(),Qt.MouseButton.LeftButton,pos=pos)
            QTest.qWait(30)
            assert field.text()==f'{last:02}.{month:02}.{year}',field.text()
            assert not cal.isVisible()
            field.close()
            w.r.db.close()
            w.r=None
        period=w.period_field('2027-01-30')
        assert period.calendarWidget().isNavigationBarVisible()
        w.close()
    print('Month-only calendar popup OK')

if __name__=='__main__':main()
