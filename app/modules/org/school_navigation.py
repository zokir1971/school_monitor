"""Explicit return to the schools directory, restricted to its filter parameters."""
from urllib.parse import urlsplit,parse_qsl,urlencode,unquote
KEYS={'region_id','district_id','settlement','governance_level','q','classification_year'}

def clean_return(value):
    if not isinstance(value,str)or len(value)>4096:return '/schools/'
    decoded=value
    for _ in range(4):decoded=unquote(decoded)
    if '\\'in decoded or any(ord(c)<32 or ord(c)==127 for c in decoded):return '/schools/'
    try:
        parts=urlsplit(value)
        if parts.scheme or parts.netloc or parts.path!='/schools/':return '/schools/'
        pairs=parse_qsl(parts.query,keep_blank_values=True,max_num_fields=30)
    except ValueError:return '/schools/'
    pairs=[(k,v)for k,v in pairs if k in KEYS]
    return '/schools/'+('?' + urlencode(pairs)if pairs else'')

def directory_return(request,**filters):
    if request.url.path=='/schools/':return clean_return('/schools/?'+request.url.query)
    return clean_return('/schools/?'+urlencode({k:(''if v is None else v)for k,v in filters.items()if k in KEYS}))
