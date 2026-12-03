"""Deterministic distribution independent of SQL and UI."""
LANGUAGES = {'kz': 'Қазақша', 'ru': 'Русский', 'uz': 'Узбекский', 'tg': 'Таджикский', 'ug': 'Уйгурский'}
LANGUAGE_ALIASES = {'казахский': 'kz', 'қазақ': 'kz', 'қазақша': 'kz', 'русский': 'ru', 'орыс': 'ru', 'узбекский': 'uz',
                    'өзбек': 'uz', 'таджикский': 'tg', 'тәжік': 'tg', 'уйгурский': 'ug', 'ұйғыр': 'ug'}


def infer_language(labels):
    normalized = [' '.join(str(s).strip().casefold().split()) for s in labels]
    codes = {LANGUAGE_ALIASES.get(s.removesuffix(' язык').removesuffix(' тілі'), s) for s in normalized}
    return next(iter(codes)) if len(codes) == 1 and next(iter(codes)) in LANGUAGES else None


def distribute(students, previous, group_count=2):
    """Balance only automatic groups; manual partitions are handled separately."""
    if not 2<=group_count<=10:raise ValueError('Invalid group count')
    ordered=sorted(students,key=lambda s:((s.last_name or '').casefold(),(s.first_name or '').casefold(),(s.middle_name or '').casefold(),s.id))
    ids={s.id for s in ordered};result={sid:n for sid,n in previous.items()if sid in ids and 1<=n<=group_count}
    counts={n:sum(v==n for v in result.values())for n in range(1,group_count+1)}
    if not result:
        q,r=divmod(len(ordered),group_count);i=0
        for n in counts:
            for student in ordered[i:i+q+(n<=r)]:result[student.id]=n
            i+=q+(n<=r)
        return result
    for student in ordered:
        if student.id not in result:
            n=min(counts,key=lambda n:(counts[n],n));result[student.id]=n;counts[n]+=1
    while max(counts.values())-min(counts.values())>1:
        source=max(counts,key=lambda n:(counts[n],-n));target=min(counts,key=lambda n:(counts[n],n))
        sid=next(s.id for s in reversed(ordered)if result[s.id]==source);result[sid]=target;counts[source]-=1;counts[target]+=1
    return result
