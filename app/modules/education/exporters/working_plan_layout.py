"""Appendix-oriented school curriculum and a separate, non-multiplied split matrix."""
from collections import defaultdict
from decimal import Decimal
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.comments import Comment

LABELS = {
 'overview': ('Свод по приложениям', 'Қосымшалар бойынша жиынтық'),
 'locality_groups': ('Деление по местности', 'Елді мекен бойынша бөлу'),
 'gender_groups': ('Мальчики / девочки', 'Ұлдар / қыздар'),
 'composition_note': ('Состав групп указан по действующим спискам; «?» — состав требует проверки. Разные составы приведены с названиями предметов. В столбце пола порядок: мальчики / девочки. Учеников на дому в обычные группы не включаем.', 'Топ құрамы қолданыстағы тізімдер бойынша берілген; «?» — құрамын тексеру қажет. Әртүрлі құрам пән атауларымен берілген. Жыныс бағанында реті: ұлдар / қыздар. Үйде оқитындар кәдімгі топтарға кірмейді.'),
 'rules_sheet': ('Правила деления', 'Бөлу ережелері'),
 'splits': ('Деление на группы', 'Топтарға бөлу'),
 'pupils': ('Количество учеников', 'Оқушылар саны'),
 'classes': ('Классы', 'Сыныптар'),
 'class_count': ('Количество классов', 'Сынып саны'),
 'weekly_total': ('Всего часов по ТУП в неделю', 'ҮОЖ бойынша апталық сағат жиыны'),
 'weekly_sum': ('Общая недельная нагрузка', 'Жалпы апталық жүктеме'),
 'annual_sum': ('Общая годовая нагрузка', 'Жалпы жылдық жүктеме'),
 'inv': ('Инвариантная нагрузка', 'Инварианттық оқу жүктемесі'),
 'var': ('Вариативная нагрузка', 'Вариативтік оқу жүктемесі'),
 'maximum': ('Общая учебная нагрузка', 'Жалпы оқу жүктемесі'),
 'split_note': ('В предметах указаны недельные часы по утверждённому плану только при фактическом делении. «—» — деления нет. Часы не умножаются на число групп. Полная нагрузка учителей — на отдельном листе.', 'Пәндерде нақты бөлінген жағдайда ғана бекітілген жоспардың апталық сағаты көрсетілген. «—» — бөлу жоқ. Сағат топ санына көбейтілмейді. Мұғалімдердің толық жүктемесі жеке парақта.'),
 'rules': ('Правила деления (один раз для всей таблицы)', 'Бөлу ережелері (бүкіл кестеге бір рет)'),
 'rule': ('Условие деления', 'Бөлу шарты'),
 'threshold': ('Минимум учеников', 'Оқушылардың ең аз саны'),
 'capacity': ('Максимум учеников в группе', 'Топтағы ең көп оқушы саны'),
 'groups': ('Число групп / предел', 'Топ саны / шегі'),
 'missing': ('Нет утверждённого плана', 'Бекітілген жоспар жоқ'),
 'uncategorized': ('Без образовательной области', 'Білім саласы көрсетілмеген'),
 'annual_note': ('Годовые часы взяты из утверждённых планов. Проверка: 1 класс — 33 недели; 2–11 классы — 34 недели. Несоответствия перечислены на листе проверок.', 'Жылдық сағат бекітілген жоспарлардан алынған. Тексеру: 1-сынып — 33 апта; 2–11-сынып — 34 апта. Сәйкессіздіктер тексеру парағында көрсетілген.'),
 'annual_mismatch': ('Проверьте годовые часы утверждённого плана', 'Бекітілген жоспардың жылдық сағатын тексеріңіз'),
 'roster_note': ('Число учеников — весь активный контингент класса, включая обучение на дому. Для условий деления учитываются ученики обычных групп. Неизвестная численность показана «?».', 'Оқушы саны — үйде оқитындарды қоса алғандағы сыныптың барлық белсенді контингенті. Бөлу шартында кәдімгі топтардың оқушылары ескеріледі. Белгісіз сан «?» түрінде көрсетіледі.'),
 'regular_pupils': ('Учеников обычных групп', 'Кәдімгі топтардың оқушылары'),
 'no_rules': ('Применимые правила не найдены; проверьте предметы и подгруппы.', 'Қолданылатын ережелер табылмады; пәндер мен кіші топтарды тексеріңіз.'),
 'approved_annual': ('Утверждено за год', 'Жылға бекітілген'),
 'grade_total': ('Итого {band} классы', '{band} сыныптар жиыны'),
 'school_total': ('Всего по школе', 'Мектеп бойынша барлығы'),
 'norm_note': ('В столбцах классов — недельные часы. Справа — общие недельный и годовой итоги. Деление на группы и обучение на дому показаны отдельно.', 'Сынып бағандарында апталық сағат берілген. Оң жақта жалпы апталық және жылдық қорытынды. Топтарға бөлу және үйде оқыту бөлек көрсетілген.'),
}

def labels(lang):
    return lambda key: LABELS[key][0 if lang=='ru' else 1]

def band(grade):
    return '1–4' if grade<=4 else '5–9' if grade<=9 else '10–11'

def source_groups(report):
    """Keep document, appendix, language, track and published revision distinct."""
    groups={}
    columns={c['plan_id']:c for c in report['columns']}
    for s in report['sources']:
        if s['kind']!='classroom' or s['plan_id'] not in columns:continue
        key=tuple(s.get(k) or '' for k in ('legal_reference','appendix','language','track','version_revision','title_ru','title_kk'))
        group=groups.setdefault(key,dict(source=s,columns=[],plan_ids=set()))
        group['columns'].append(columns[s['plan_id']]);group['plan_ids'].add(s['plan_id'])
    for g in groups.values():
        g['columns'].sort(key=lambda c:(c['grade'],c['name'],c['id']))
        g['rows']=[r for r in report['curriculum'] if r['plan_id'] in g['plan_ids']]
    return sorted(groups.values(),key=lambda g:(min(c['grade'] for c in g['columns']),str(g['source']['appendix']),g['source']['language'],g['source']['track'] or '',g['source']['version_revision']))

def stripe(sheet,row,blue=False):
    for cell in sheet[row]:
        cell.fill=PatternFill('solid',fgColor='2457EF' if blue else 'EAF0FF')
        cell.font=Font(bold=True,color='FFFFFF' if blue else '102A43')

def title(sheet,report,tr,text,last,append):
    for r,value in enumerate([report['school_name'],text,tr('home_draft' if report['issues'] or report.get('annual_warnings') else 'home_checked')+' · '+tr('rup_approved_only')+' · '+str(report['day'])],1):
        append(sheet,[value]);sheet.merge_cells(start_row=r,start_column=1,end_row=r,end_column=max(2,last));sheet.row_dimensions[r].height=32

def curriculum_sheet(wb,group,report,tr,lang,append,index):
    L=labels(lang);s=group['source'];columns=group['columns'];last=len(columns)+4
    # A numeric prefix guarantees unique Excel names even for repeated appendix identifiers.
    prefix='Прил.' if lang=='ru' else 'Қос.'
    appendix=str(s['appendix'] or '—')
    name=f'{index:02d} {prefix} {appendix} {s["language"]}'
    for char in '[]:*?/\\':name=name.replace(char,'-')
    sheet=wb.create_sheet(name[:31])
    for value in (report['school_name'],tr('rup_title')+' · '+str(report['year'])+'–'+str(report['year']+1)):
        append(sheet,[value]);r=sheet.max_row;sheet.merge_cells(start_row=r,start_column=1,end_row=r,end_column=last);sheet.row_dimensions[r].height=22
    for value in [s['title_ru' if lang=='ru' else 'title_kk'],s['legal_reference']+' · '+tr('appendix')+': '+appendix+' · '+tr('revision')+': '+str(s['version_revision'])+' · '+tr('catalog_lang_'+s['language'])+(' · '+tr('catalog_track_'+s['track']) if s['track'] else ''),L('annual_note')]:
        append(sheet,[value]);r=sheet.max_row;sheet.merge_cells(start_row=r,start_column=1,end_row=r,end_column=last);sheet.row_dimensions[r].height=30
    append(sheet,['№',tr('subject')]+[c['name'] for c in columns]+[L('weekly_sum'),L('annual_sum')]);header=sheet.max_row;stripe(sheet,header,True)
    sheet.row_dimensions[header].height=42
    seq=0;component_totals=[]
    for component in ('invariant','variable'):
        append(sheet,[tr(component)]);r=sheet.max_row;sheet.merge_cells(start_row=r,start_column=1,end_row=r,end_column=last);stripe(sheet,r)
        categories=defaultdict(list)
        for row in group['rows']:
            if row['component']==component:categories[(row.get('category_order',9999),row.get('category_id') or 0,row.get('category_ru',''),row.get('category_kk',''))].append(row)
        subject_rows=[]
        for category,rows in sorted(categories.items()):
            category_row=None
            if component=='invariant':
                append(sheet,[None,category[2 if lang=='ru' else 3] or L('uncategorized')]);category_row=sheet.max_row;stripe(sheet,category_row)
            grouped={}
            for row in rows:
                key=(row['subject_id'],row['name_ru'].strip().casefold(),row['name_kk'].strip().casefold())
                item=grouped.setdefault(key,dict(row=row,cells=defaultdict(lambda:Decimal(0)),annual=Decimal(0)))
                item['cells'][row['class_id']]+=row['weekly'];item['annual']+=row['annual']
            first=sheet.max_row+1
            for item in sorted(grouped.values(),key=lambda x:(x['row'].get('subject_order',9999),x['row'].get('norm_order',0),x['row']['name_ru'])):
                seq+=1;row=item['row'];append(sheet,[seq,row['name_ru' if lang=='ru' else 'name_kk']]+[item['cells'].get(c['id']) for c in columns]+[sum(item['cells'].values(),Decimal(0)),item['annual']]);subject_rows.append(sheet.max_row)
            if category_row:
                for col in range(3,last+1):sheet.cell(category_row,col,sum((sheet.cell(r,col).value or 0 for r in range(first,sheet.max_row+1)),Decimal(0)))
        append(sheet,[None,L('inv' if component=='invariant' else 'var')]);r=sheet.max_row;component_totals.append(r)
        for col in range(3,last+1):sheet.cell(r,col,sum((sheet.cell(i,col).value or 0 for i in subject_rows),Decimal(0)))
        stripe(sheet,r)
    append(sheet,[None,L('maximum')]);r=sheet.max_row
    for col in range(3,last+1):sheet.cell(r,col,sum(sheet.cell(i,col).value for i in component_totals))
    stripe(sheet,r,True)
    sheet.freeze_panes=f'C{header+1}';sheet.print_title_rows=f'1:{header}';sheet.print_title_cols='A:B';sheet.print_area=sheet.dimensions
    sheet.column_dimensions['A'].width=5;sheet.column_dimensions['B'].width=38
    for col in range(3,last+1):sheet.column_dimensions[get_column_letter(col)].width=14 if col>last-2 else 6
    return sheet

def split_sheet(wb,report,tr,lang,append,table):
    L=labels(lang);sheet=wb.create_sheet(L('splits'))
    rows=report['classroom'];subjects={r['subject_id']:r['name_ru' if lang=='ru' else 'name_kk'] for r in rows if r['groups']>1}
    def subject_order(sid):
        text=subjects[sid].casefold()
        # Presentation order only; keep actual subject identities and names intact.
        for order,tokens in enumerate((('казах','қазақ'),('русск','орыс'),('англий','ағылшын','иностран','шетел'),('информат','цифров','цифрл'),('художествен','көркем','технолог'))):
            if any(token in text for token in tokens):return order,subjects[sid],sid
        return 99,subjects[sid],sid
    subject_ids=sorted(subjects,key=subject_order);last=5+len(subject_ids)
    title(sheet,report,tr,L('splits'),last,append)
    append(sheet,[tr('class'),L('pupils'),L('locality_groups'),L('gender_groups'),L('weekly_total')]+[subjects[i] for i in subject_ids]);header=sheet.max_row;stripe(sheet,header,True)
    sheet.row_dimensions[header].height=64
    columnmap={c['id']:c for c in report['columns']};grand=[]
    for b in ('1–4','5–9','10–11'):
        entries=[]
        for c in sorted(columnmap.values(),key=lambda c:(c['grade'],c['name'],c['id'])):
            if band(c['grade'])!=b:continue
            lines=[r for r in report['curriculum'] if r['class_id']==c['id']]
            split=[r for r in rows if r['class_id']==c['id'] and r['groups']>1]
            values=[c['name'],c['pupils'] if c['roster_known'] else '?',composition_text(split,'locality',lang),composition_text(split,'gender',lang),sum((r['weekly'] for r in lines),Decimal(0))]
            values += [sum((r['weekly'] for r in split if r['subject_id']==sid),Decimal(0)) or '—' for sid in subject_ids]
            append(sheet,values);entries.append(values);grand.append(values)
            sheet.cell(sheet.max_row,2).comment=Comment(L('regular_pupils')+': '+str(c['regular_pupils']),'School Monitor')
        append(sheet,[L('grade_total').format(band=b)]+[('—' if col in (2,3) else '?' if col==1 and any(v[col]=='?' for v in entries) else sum((v[col] for v in entries if isinstance(v[col],(Decimal,int))),Decimal(0))) for col in range(1,last)])
        stripe(sheet,sheet.max_row)
    append(sheet,[L('school_total')]+[('—' if col in (2,3) else '?' if col==1 and any(v[col]=='?' for v in grand) else sum((v[col] for v in grand if isinstance(v[col],(Decimal,int))),Decimal(0))) for col in range(1,last)]);stripe(sheet,sheet.max_row,True)
    final=sheet.max_row
    for value in (L('split_note'),L('composition_note'),L('roster_note')):
        append(sheet,[value]);r=sheet.max_row;sheet.merge_cells(start_row=r,start_column=1,end_row=r,end_column=last);sheet.row_dimensions[r].height=45
    sheet.freeze_panes=f'F{header+1}';sheet.print_title_rows=f'1:{header}';sheet.print_title_cols='A:E'
    sheet.print_area=sheet.dimensions
    sheet.column_dimensions['A'].width=21;sheet.column_dimensions['B'].width=13
    for col in (3,4):sheet.column_dimensions[get_column_letter(col)].width=19
    sheet.column_dimensions['E'].width=18
    for col in range(6,last+1):sheet.column_dimensions[get_column_letter(col)].width=19
    for r in range(header+1,final+1):sheet.row_dimensions[r].height=25
    return sheet


def composition_text(rows,kind,lang):
    found={}
    for row in rows:
        if row.get('split_kind','locality')!=kind:continue
        name=row['name_ru' if lang=='ru' else 'name_kk']
        found[name]=row.get('split_composition')
    if not found:return '—'
    values=set(found.values())
    if len(values)==1:
        value=next(iter(values))
        return ' / '.join(map(str,value)) if value else '?'
    return '\n'.join(name+': '+(' / '.join(map(str,value)) if value else '?') for name,value in sorted(found.items()))


def front(wb,report,tr,lang,append,table):
    L=labels(lang);groups=source_groups(report)
    sheet=wb.create_sheet(L('overview'))
    title(sheet,report,tr,tr('rup_title')+' · '+str(report['year'])+'–'+str(report['year']+1),10,append)
    headers=[tr('appendix'),tr('catalog'),tr('language'),tr('track'),L('classes'),L('class_count'),L('inv'),L('var'),L('weekly_sum'),L('annual_sum')]
    append(sheet,headers);stripe(sheet,4,True)
    for i,g in enumerate(groups,1):
        s=g['source'];rows=g['rows'];inv=sum((r['weekly'] for r in rows if r['component']=='invariant'),Decimal(0));var=sum((r['weekly'] for r in rows if r['component']=='variable'),Decimal(0))
        append(sheet,[str(s['appendix'] or '—')+' · '+tr('revision')+' '+str(s['version_revision']),s['title_ru' if lang=='ru' else 'title_kk'],tr('catalog_lang_'+s['language']),tr('catalog_track_'+s['track']) if s['track'] else '—',', '.join(c['name'] for c in g['columns']),len(g['columns']),inv,var,inv+var,sum((r['annual'] for r in rows),Decimal(0))])
        detail=curriculum_sheet(wb,g,report,tr,lang,append,i)
        sheet.cell(sheet.max_row,1).hyperlink="#'"+detail.title.replace("'","''")+"'!A1"
        sheet.cell(sheet.max_row,1).style='Hyperlink'
    append(sheet,[L('school_total')]+[None]*4+[sum(len(g['columns']) for g in groups)]+[sum((sheet.cell(r,c).value or 0 for r in range(5,sheet.max_row+1)),Decimal(0)) for c in range(7,11)])
    stripe(sheet,sheet.max_row,True)
    for key,value in report['issues']:
        if key=='home_missing_class':append(sheet,[L('missing'),value])
    sheet.freeze_panes='F5';sheet.print_title_rows='1:4'
    for col,width in enumerate([23,60,20,20,36,13,18,18,18,20],1):sheet.column_dimensions[get_column_letter(col)].width=width
    split_sheet(wb,report,tr,lang,append,table)

def annual_checks(report,lang):
    L=labels(lang);columns={c['id']:c for c in report['columns']};result=[]
    for r in report['curriculum']:
        c=columns[r['class_id']];weeks=33 if c['grade']==1 else 34
        if r['annual']!=r['weekly']*weeks:
            result.append([L('annual_mismatch'),c['name']+' · '+r['name_ru' if lang=='ru' else 'name_kk']+': '+str(r['weekly'])+' × '+str(weeks)+' = '+str(r['weekly']*weeks)+'; '+L('approved_annual')+': '+str(r['annual'])])
    return result
