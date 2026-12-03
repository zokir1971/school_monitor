"""Explicit source values only; no inference from names or identification numbers."""
def parse_sex(value):
    value=str(value or '').strip().casefold()
    if not value:return None
    if value in {'male','m','м','мужской','мальчик','ұл','ер','ер бала'}:return 'male'
    if value in {'female','f','ж','женский','девочка','қыз','әйел','қыз бала'}:return 'female'
    raise ValueError('некорректное значение колонки пола')
