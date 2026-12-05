"""Superuser authors normative versions; school administrators own school plans."""
from urllib.parse import urlencode
from fastapi import APIRouter,Depends,Request,HTTPException
from starlette.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError
from app.db.session import get_db
from app.modules.users.deps import require_roles
from app.modules.users.enums import UserRole
from app.core.i18n import resolve_language
from app.routers.web.web_common import templates
from app.routers.web.education.class_curriculum_web import show,check_csrf,school_id,current_year
from app.modules.education.helpers.study_plan_i18n import translator
from app.modules.education.helpers.study_plan_policy import applicable,validate_allocations,StudyPlanError
from app.modules.education.services.study_plan_service import StudyPlanService as Service,integer
from app.modules.education.repositories.study_plan_repo import StudyPlanRepo as Repo
from sqlalchemy import select
from app.modules.education.models import CurriculumSubjectRule

router=APIRouter(tags=['education-study-plans'])

def language(request,user):return resolve_language(request,user)
def notice(key):return 'invariant_error'if key=='invariant'else key

def location(request,name,**params):return str(request.url_for(name))+'?'+urlencode({k:v for k,v in params.items()if v is not None})

async def submitted(request,user):
    form=await request.form()
    if len(form)>5000:raise HTTPException(400,'Too many fields')
    try:check_csrf(request,form)
    except HTTPException as exc:raise HTTPException(403,translator(language(request,user))('csrf'))from exc
    if len(set(form.keys()))!=len(list(form.multi_items())):raise HTTPException(400,'Duplicate fields')
    return form

@router.get('/planning/super/education/study-plans',name='super_study_plans')
async def super_page(request:Request,version_id:int|None=None,school_id_filter:int|None=None,group_year:int|None=None,school_q:str='',group_rule_id:int|None=None,group_policy_id:int|None=None,db:AsyncSession=Depends(get_db),user=Depends(require_roles(UserRole.SUPERUSER))):
    lang=language(request,user);v=await Repo.version(db,version_id)if version_id else None
    if version_id and not v:raise HTTPException(404)
    from app.modules.education.services.foreign_language_service import options
    from app.modules.education.services.grouping_policy_service import policies,KINDS,MODES
    from app.modules.org.models import School
    gyear=group_year if group_year is not None else current_year()
    if not 2000<=gyear<=2100 or len(school_q)>100:raise HTTPException(400)
    school_matches=[]
    school=(await db.execute(select(School.id,School.name).where(School.id==school_id_filter))).first()if school_id_filter else None
    selected_rule=await db.get(CurriculumSubjectRule,group_rule_id)if group_rule_id else None
    if selected_rule and(not v or selected_rule.curriculum_version_id!=v.id):raise HTTPException(404)
    configured_policies=await policies(db,gyear,version_id=v.id)if v else[]
    current_policy=next((p for p in configured_policies if p.id==group_policy_id and selected_rule and p.rule_id==selected_rule.id),None)if group_policy_id else next((p for p in configured_policies if selected_rule and p.rule_id==selected_rule.id and p.scope_key=='kind:general'),None)
    if group_policy_id and not current_policy:raise HTTPException(404)
    from app.modules.org.classification_i18n import translator as profile_translator
    return show(request,user,'education/study_plan_catalog.html',dict(profile_tr=profile_translator(lang),tr=translator(lang),lang=lang,foreign_options=await options(db),group_year=gyear,school_q=school_q,school_matches=school_matches,group_school=school,group_kinds=KINDS,group_modes=MODES,group_selected_rule=selected_rule,group_current_policy=current_policy,group_classes=await Repo.classes(db,school.id,gyear)if school else[],group_policies=configured_policies,
        versions=await Repo.versions(db),version=v,norms=await Repo.norms(db,v.id)if v else[],subjects=await Repo.subjects(db),year=current_year(),
        version_rules=list((await db.scalars(select(CurriculumSubjectRule).where(CurriculumSubjectRule.curriculum_version_id==v.id).order_by(CurriculumSubjectRule.id))).all())if v else[],
        message_key=notice(request.query_params.get('notice',''))))

@router.post('/planning/super/education/study-plans',name='super_study_plans_save')
async def super_save(request:Request,db:AsyncSession=Depends(get_db),user=Depends(require_roles(UserRole.SUPERUSER))):
    form=await submitted(request,user);vid=None
    try:
        action=form.get('action');vid=integer(form.get('version_id','0'),0)or None
        if action in {'group_policy','group_defaults'}:
            from app.modules.education.services.grouping_policy_service import save_policy,defaults
            target=await Repo.version(db,vid)if vid else None
            if not target:raise StudyPlanError('missing')
            year=integer(form.get('group_year'),2000,2100)
            if action=='group_defaults':
                if form.get('confirmed')!='yes':raise StudyPlanError('confirm')
                from app.modules.education.models_study_plans import CurriculumVersion
                targets=list((await db.scalars(select(CurriculumVersion.id).where(CurriculumVersion.status=='published',CurriculumVersion.year_from<=year,CurriculumVersion.year_to>=year))).all())if form.get('all_versions')=='yes'else[vid]
                await defaults(db,targets,year,user.id)
            else:
                rule_id=integer(form.get('rule_id'));rule=await db.get(CurriculumSubjectRule,rule_id)
                if not rule or rule.curriculum_version_id!=vid:raise StudyPlanError('missing')
                targets=list((await db.scalars(select(CurriculumSubjectRule.id).where(CurriculumSubjectRule.curriculum_version_id==vid,CurriculumSubjectRule.is_active.is_(True)))).all())if form.get('apply_all')=='yes'else[rule_id]
                for target_id in targets:await save_policy(db,target_id,year,str(form.get('school_kind')),str(form.get('group_mode')),form.get('group_count'),form.get('urban_threshold'),form.get('rural_threshold'),form.get('threshold'),form.get('max_group_size'),form.get('basis',''),user.id,integer(form.get('target_school_id','0')or'0',0)or None,integer(form.get('target_class_id','0')or'0',0)or None,form.get('min_group_count','1'))
        elif action=='foreign_catalog':
            from app.modules.education.services.foreign_language_service import catalog
            await catalog(db)
        elif action=='publish_batch':
            keys=[key for key in form if key.startswith('publish_version_')]
            if any(form[key]!='yes' for key in keys):raise StudyPlanError('fields')
            await Service.publish_batch(db,[key.removeprefix('publish_version_')for key in keys],user.id,form.get('confirmed')=='yes')
        elif action=='create':vid=await Service.create_version(db,user.id,form)
        elif vid:
            if action=='header':await Service.save_header(db,vid,form)
            elif action=='line':await Service.save_line(db,vid,form)
            elif action=='delete':await Service.delete_line(db,vid,integer(form.get('line_id')))
            elif action=='publish':await Service.publish(db,vid,user.id,form.get('confirmed')=='yes')
            elif action=='clone':vid=await Service.clone(db,vid,user.id)
            else:raise StudyPlanError('fields')
        else:raise StudyPlanError('fields')
        await db.commit();message='published_batch'if action=='publish_batch'else'saved'
    except StudyPlanError as exc:await db.rollback();message=str(exc)
    except IntegrityError:await db.rollback();message='conflict'
    return RedirectResponse(location(request,'super_study_plans',version_id=vid,notice=notice(message),group_year=form.get('group_year')if str(form.get('group_year','')).isdigit()else None,school_id_filter=(form.get('school_id')or form.get('target_school_id'))if str(form.get('school_id')or form.get('target_school_id')or'').isdigit()else None)+('#grouping-settings'if str(form.get('action','')).startswith('group_')else''),303)

@router.get('/education/study-plans',name='school_study_plans')
async def school_page(request:Request,academic_year_start:int|None=None,plan_id:int|None=None,db:AsyncSession=Depends(get_db),user=Depends(require_roles(UserRole.SCHOOL_ADMIN))):
    sid=school_id(user);year=academic_year_start if academic_year_start is not None else current_year()
    if not 2000<=year<=2100:raise HTTPException(400)
    lang=language(request,user);classes=await Repo.classes(db,sid,year)
    versions=await Repo.versions(db)
    from app.modules.org.school_classification import effective
    from app.modules.education.services.subject_options import school_kind_code
    profile=(await effective(db,[sid],year)).get(sid)
    candidates={}
    for c in classes:
        families={}
        for v in versions:
            if applicable(v,c)and profile and school_kind_code(v.school_kind)==profile.school_kind and(v.code not in families or v.revision>families[v.code].revision):families[v.code]=v
        candidates[c.id]=list(families.values())
    plans=await Repo.plans(db,sid,[c.id for c in classes])
    selected=await Repo.plan(db,sid,plan_id)if plan_id else None
    if plan_id and(not selected or selected.class_id not in {c.id for c in classes}):raise HTTPException(404)
    v=await Repo.version(db,selected.version_id)if selected else None
    norms=await Repo.norms(db,v.id)if v else[];rows=await Repo.allocations(db,selected.id)if selected else[]
    from app.modules.education.services.study_plan_courses import grouped
    courses=await grouped(db,selected.id)if selected else{}
    from app.modules.education.services.foreign_language_service import mapping,current,options
    foreign_choice=await current(db,sid,year);foreign_options=await options(db);foreign_problem=None
    try:foreign_mapping=await mapping(db,sid,year)
    except ValueError as exc:foreign_mapping={};foreign_problem=str(exc)
    expected={r.id:r for r in norms};error=None;missing=[];extra=[]
    if selected:
        try:validate_allocations(v,norms,{r.version_line_id:(r.weekly,r.annual)for r in rows})
        except StudyPlanError as exc:error=notice(str(exc))
        offers=await Repo.offers(db,sid,selected.class_id)
        desired={foreign_mapping.get(expected[r.version_line_id].subject_id,expected[r.version_line_id].subject_id) for r in rows if r.weekly>0}
        subjects={s.id:(s.name_ru or s.name_kz)if lang=='ru'else s.name_kz for s in await Repo.subjects(db)}
        names={foreign_mapping.get(r.subject_id,r.subject_id):subjects.get(foreign_mapping[r.subject_id],r.name_ru if lang=='ru'else r.name_kk)if r.subject_id in foreign_mapping else(r.name_ru if lang=='ru'else r.name_kk)for r in norms}
        missing=[names[s]for s in sorted(desired-offers)];extra=[subjects.get(s,'#'+str(s))for s in sorted(offers-desired)]
    from app.modules.education.services.school_plan_batch import groups
    return show(request,user,'education/school_study_plans.html',dict(tr=translator(lang),lang=lang,year=year,classes=classes,
        class_groups=groups(classes,candidates,plans,{v.id:v for v in versions}),candidates=candidates,plans=plans,selected=selected,selected_class=next((c for c in classes if selected and c.id==selected.class_id),None),versions_by_id={v.id:v for v in versions},version=v,norms=expected,rows=rows,courses=courses,validation_error=error,foreign_choice=foreign_choice,foreign_options=foreign_options,foreign_mapping=foreign_mapping,foreign_subject_names={s.id:(s.name_ru or s.name_kz)if lang=='ru'else s.name_kz for s in foreign_options},foreign_problem=foreign_problem,
        missing_offers=missing,extra_offers=extra,message_key=notice(request.query_params.get('notice',''))))

@router.post('/education/study-plans',name='school_study_plans_save')
async def school_save(request:Request,db:AsyncSession=Depends(get_db),user=Depends(require_roles(UserRole.SCHOOL_ADMIN))):
    form=await submitted(request,user);sid=school_id(user);pid=None;year=current_year()
    try:
        year=integer(form.get('academic_year_start'),2000,2100)
        action=form.get('action')
        if action=='foreign_languages':
            from app.modules.education.services.foreign_language_service import save
            await save(db,sid,year,integer(form.get('primary_subject_id')),integer(form.get('secondary_subject_id','0'),0)or None,user.id,integer(form.get('foreign_revision','0'),0))
        elif action=='batch_create':
            choices={integer(k.removeprefix('class_')):integer(v)for k,v in form.items()if k.startswith('class_')and v}
            await Service.create_class_batch(db,sid,year,user.id,choices,form.get('confirmed')=='yes')
        elif action=='revise_variable':
            source_id=integer(form.get('plan_id'))
            source=await Repo.plan(db,sid,source_id)
            if not source:raise StudyPlanError('missing')
            c=await Repo.school_class(db,sid,source.class_id)
            if not c or c.academic_year_start!=year:raise StudyPlanError('context')
            pid=await Service.revise_variable(db,sid,source_id,user.id)
        elif action=='create':
            cid=integer(form.get('class_id'));c=await Repo.school_class(db,sid,cid)
            if not c or c.academic_year_start!=year:raise StudyPlanError('context')
            pid=await Service.create_plan(db,sid,cid,integer(form.get('version_id')),user.id,form.get('confirmed')=='yes')
        elif action in {'save','approve'}:
            pid=integer(form.get('plan_id'))
            p=await Repo.plan(db,sid,pid)
            if not p:raise StudyPlanError('missing')
            c=await Repo.school_class(db,sid,p.class_id)
            if not c or c.academic_year_start!=year:raise StudyPlanError('context')
            await Service.save_plan(db,sid,pid,user.id,form,approve=action=='approve')
        else:raise StudyPlanError('fields')
        await db.commit();message={'approve':'plan_approved_notice','batch_create':'plans_created_notice','revise_variable':'variable_revision_created','foreign_languages':'foreign_saved'}.get(action,'saved')
    except StudyPlanError as exc:await db.rollback();message=str(exc)
    except IntegrityError:await db.rollback();message='conflict'
    return RedirectResponse(location(request,'school_study_plans',academic_year_start=year,plan_id=pid,notice=notice(message))+('#foreign-languages'if form.get('action')=='foreign_languages'else '#study-plan' if pid else '#class-plans'),303)


def group_response(request,user,ctx,year,lang,message=None,form=None,status_code=200):
    from app.modules.education.services.school_plan_batch import editor,restore_editor,display_totals
    view=restore_editor(ctx,form)if form is not None else editor(ctx)
    view.setdefault('course_markers',set(view['courses']))
    response=show(request,user,'education/school_study_plan_group.html',dict(tr=translator(lang),lang=lang,year=year,ctx=ctx,version=ctx.version,norms={n.id:n for n in ctx.norms},ids=','.join(str(c.id)for c in ctx.classes),message_key=message or request.query_params.get('notice',''),changed=request.query_params.get('changed','0'),unchanged=request.query_params.get('unchanged','0'),totals=display_totals(view['rows']),**view))
    response.status_code=status_code
    return response


@router.get('/education/study-plans/group',name='school_study_plan_group')
async def school_group_page(request:Request,class_ids:str,version_id:int,academic_year_start:int,db:AsyncSession=Depends(get_db),user=Depends(require_roles(UserRole.SCHOOL_ADMIN))):
    from app.modules.education.services.school_plan_batch import context,editor,class_ids as parse_ids
    sid=school_id(user);lang=language(request,user)
    try:
        year=integer(academic_year_start,2000,2100)
        ctx=await context(db,sid,year,version_id,parse_ids(class_ids))
    except StudyPlanError as exc:raise HTTPException(400,translator(lang)(str(exc)))from exc
    return group_response(request,user,ctx,year,lang)


@router.post('/education/study-plans/group/open',name='school_study_plan_group_open')
async def school_group_open(request:Request,db:AsyncSession=Depends(get_db),user=Depends(require_roles(UserRole.SCHOOL_ADMIN))):
    from app.modules.education.services.school_plan_batch import context
    form=await submitted(request,user);sid=school_id(user)
    try:
        year=integer(form.get('academic_year_start'),2000,2100);vid=integer(form.get('version_id'))
        ids=[integer(k.removeprefix('class_'))for k in form if k.startswith('class_')and form[k]=='yes']
        ctx=await context(db,sid,year,vid,ids)
    except StudyPlanError as exc:
        return RedirectResponse(location(request,'school_study_plans',academic_year_start=form.get('academic_year_start'),notice=str(exc))+'#class-plans',303)
    return RedirectResponse(location(request,'school_study_plan_group',academic_year_start=year,version_id=vid,class_ids=','.join(str(c.id)for c in ctx.classes))+'#study-plan',303)


@router.post('/education/study-plans/group',name='school_study_plan_group_save')
async def school_group_save(request:Request,db:AsyncSession=Depends(get_db),user=Depends(require_roles(UserRole.SCHOOL_ADMIN))):
    from app.modules.education.services.school_plan_batch import save,class_ids as parse_ids
    form=await submitted(request,user);sid=school_id(user)
    try:year=integer(form.get('academic_year_start'),2000,2100);vid=integer(form.get('version_id'));ids=parse_ids(form.get('class_ids',''))
    except StudyPlanError as exc:raise HTTPException(400,translator(language(request,user))(str(exc)))from exc
    from types import SimpleNamespace
    actor=SimpleNamespace(**{key:getattr(user,key,None)for key in ['id','username','school_id','region_id','is_active','full_name','role','ui_language']})
    lang=language(request,user);action=form.get('action');result={};failed=False
    try:
        if action not in {'save','approve'}:raise StudyPlanError('fields')
        result=await save(db,sid,year,vid,ids,user.id,form,approve=action=='approve')
        await db.commit()
        message='group_nochanges'if not result['changed']else'group_approved'if action=='approve'else'group_saved'
    except StudyPlanError as exc:await db.rollback();message=str(exc);failed=True
    except IntegrityError:await db.rollback();message='conflict';failed=True
    if failed:
        from app.modules.education.services.school_plan_batch import context
        try:ctx=await context(db,sid,year,vid,ids)
        except StudyPlanError:return RedirectResponse(location(request,'school_study_plans',academic_year_start=year,notice=message)+'#class-plans',303)
        return group_response(request,actor,ctx,year,lang,message,form if message not in {'group_stale','stale','context','conflict'}else None,status_code=422)
    return RedirectResponse(location(request,'school_study_plan_group',academic_year_start=year,version_id=vid,class_ids=','.join(map(str,ids)),notice=message,**result)+'#study-plan',303)

from app.routers.web.education.home_education_web import router as home_router
router.include_router(home_router)

from app.routers.web.education.teacher_weekly_load_web import router as teacher_load_router
router.include_router(teacher_load_router)
