"""School RUP matrices, load reconciliation and traceable approved sources."""
from io import BytesIO
from decimal import Decimal
from datetime import datetime,timezone
from math import ceil
from copy import copy
from openpyxl import Workbook
from openpyxl.styles import Font,PatternFill,Border,Side,Alignment
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.page import PageMargins
from openpyxl.workbook.properties import CalcProperties

BLUE='2457EF';PALE='EAF0FF';LINE='DCE4EF'

def safe(value):
    if isinstance(value,str):
        value=''.join(c for c in value if ord(c)>=32 or c in '\n\t\r')
        return "'"+value if value.lstrip().startswith(('=','+','-','@'))else value
    if isinstance(value,datetime):return value.replace(tzinfo=value.tzinfo or timezone.utc).astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
    return value


def append(sheet,values):sheet.append([safe(v)for v in values])


def table(wb,name,headers,rows):
    sheet=wb.create_sheet(name);append(sheet,headers)
    for row in rows:append(sheet,row)
    sheet.freeze_panes='A2';sheet.auto_filter.ref=sheet.dimensions
    for cell in sheet[1]:cell.font=Font(bold=True,color='FFFFFF');cell.fill=PatternFill('solid',fgColor=BLUE)
    for col in sheet.columns:
        sheet.column_dimensions[col[0].column_letter].width=min(65,max(14,max(len(str(c.value or''))for c in col)+2))
    sheet.row_dimensions[1].height=32
    return sheet


def export(report,tr,lang):
    wb=Workbook();wb.remove(wb.active);wb.calculation=CalcProperties(calcId=191029,fullCalcOnLoad=True,forceFullCalc=True)
    from .working_plan_layout import front,annual_checks
    report=dict(report,annual_warnings=annual_checks(report,lang))
    front(wb,report,tr,lang,append,table)
    # The first two sheets are learning-hour norms. This sheet reconciles teacher load separately.
    load=[]
    for r in report['classroom']:
        load.append([r['class_name'],tr(r['component']),r['name_ru'if lang=='ru'else'name_kk'],r['weekly'],r['groups'],r['extra_weekly'],Decimal(0),r['teacher_weekly'],r['teacher_annual']])
    for r in report['home']:
        load.append([r['class_name']+' · '+r['student'],tr('home'),r['name_ru'if lang=='ru'else'name_kk'],Decimal(0),1,Decimal(0),r['weekly'],r['weekly'],r['annual']])
    sheet=table(wb,tr('rup_sheet_load'),[tr('home_col_class_name'),tr('component'),tr('subject'),tr('home_class_weekly'),tr('home_col_groups'),tr('home_split_weekly'),tr('home_home_weekly'),tr('home_teacher_weekly'),tr('rup_load_annual')],load)
    end=sheet.max_row;sheet.append([tr('total')]);r=sheet.max_row
    for col in [4,6,7,8,9]:
        letter=get_column_letter(col);sheet.cell(r,col,sum((sheet.cell(i,col).value or 0 for i in range(2,end+1)),Decimal(0)))
    sheet.auto_filter.ref=f'A1:I{end}'
    home=[]
    for r in report['home_register']:
        home.append([r['class_name'],r['student'],tr(r['component']),r['name_ru'if lang=='ru'else'name_kk'],r['weekly'],r['annual'],r['starts_on'],r['ends_on'],tr('rup_included'if r['included']else'rup_outside_date'),r['plan_id']])
    sheet=table(wb,tr('home_sheet_home'),[tr('class'),tr('home_student'),tr('component'),tr('subject'),tr('weekly'),tr('rup_home_annual'),tr('home_col_starts_on'),tr('home_col_ends_on'),tr('rup_current_load'),'ID'],home);sheet.column_dimensions['J'].hidden=True
    sources=[]
    for s in report['sources']:
        sources.append([tr(s['kind']),s['class_name'],s['student'],s['plan_revision'],s['approved_at'],s['title_ru'if lang=='ru'else'title_kk'],s['appendix'],s['version_revision'],tr('catalog_lang_'+s['language']),tr('catalog_track_'+s['track'])if s['track']else'—',s['legal_reference'],s['starts_on'],s['ends_on'],s['plan_id'],s['version_id']])
    sheet=table(wb,tr('rup_sheet_sources'),[tr('home_delivery'),tr('class'),tr('home_student'),tr('rup_plan_revision'),tr('rup_approved_at'),tr('catalog'),tr('appendix'),tr('revision'),tr('language'),tr('track'),tr('legal_reference'),tr('home_col_starts_on'),tr('home_col_ends_on'),'RUP ID','TUP ID'],sources)
    sheet.column_dimensions['N'].hidden=True;sheet.column_dimensions['O'].hidden=True
    checks=[[tr('home_draft')if report['issues'] or report['annual_warnings'] else tr('home_checked'),report['school_name']],[tr('home_asof'),report['day']],[tr('rup_matrix_note'),tr('rup_annual_note')],[tr('rup_approved_only'),tr('rup_pending')+': '+', '.join(report['pending'])]]
    checks.extend([tr(key),value]for key,value in report['issues'])
    checks.extend(report['annual_warnings'])
    checks.append([tr('rup_current_load'),tr('home_norm_notice')])
    table(wb,tr('home_sheet_checks'),[tr('status'),tr('rup_detail')],checks)
    for sheet in wb:
        sheet.sheet_view.showGridLines=False;sheet.sheet_properties.pageSetUpPr.fitToPage=True
        sheet.page_setup.orientation='landscape';sheet.page_setup.paperSize=sheet.PAPERSIZE_A3;sheet.page_setup.fitToWidth=1;sheet.page_setup.fitToHeight=0
        sheet.page_margins=PageMargins(left=.25,right=.25,top=.35,bottom=.35)
        for row in sheet:
            if row[0].row>1:sheet.row_dimensions[row[0].row].height=max(sheet.row_dimensions[row[0].row].height or 0,19)
            for cell in row:
                font=copy(cell.font);font.sz=10;cell.font=font
                cell.alignment=Alignment(vertical='center',wrap_text=True,horizontal='right'if cell.data_type in {'n','f'}else'left')
                cell.border=Border(bottom=Side(style='hair',color=LINE))
                if cell.data_type in {'n','f'}:cell.number_format='0' if isinstance(cell.value,(int,float,Decimal)) and Decimal(str(cell.value))==Decimal(str(cell.value)).to_integral_value() else '0.##'
        if sheet.title==tr('rup_sheet_load'):
            for row in range(2,sheet.max_row):sheet.cell(row,5).number_format='0'
        if sheet.title==tr('rup_sheet_sources'):
            for row in range(2,sheet.max_row+1):sheet.cell(row,4).number_format='0';sheet.cell(row,8).number_format='0'
        if sheet.title==tr('home_sheet_checks'):
            for row in range(2,sheet.max_row+1):sheet.row_dimensions[row].height=75
        for row in sheet:
            number=row[0].row
            if any(m.min_row==m.max_row==number and m.min_col==1 for m in sheet.merged_cells.ranges):continue
            lines=max((max((ceil(len(part)/max(8,(sheet.column_dimensions[c.column_letter].width or 13)-2))for part in str(c.value or'').split('\n')),default=1)if c.data_type not in {'n','f'}else 1 for c in row),default=1)
            sheet.row_dimensions[number].height=max(sheet.row_dimensions[number].height or 0,min(240,lines*12+5))
        sheet.oddFooter.center.text='&P / &N'
    output=BytesIO();wb.save(output);return output.getvalue()
