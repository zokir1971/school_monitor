"""Serve bounded, authenticated audio with seeking; never expose storage URLs."""
import re
from starlette.responses import Response

def wav_response(content,range_header=None):
    headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff','Accept-Ranges':'bytes'}
    if not content.startswith(b'RIFF') or content[8:12]!=b'WAVE':return Response(status_code=404,headers=headers)
    total=len(content)
    if range_header:
        match=re.fullmatch(r'bytes=(\d*)-(\d*)',range_header)
        if not match or not any(match.groups()):return Response(status_code=416,headers=dict(headers,**{'Content-Range':f'bytes */{total}'}))
        a,b=match.groups()
        if len(a)>20 or len(b)>20:return Response(status_code=416,headers=headers)
        start=int(a) if a else max(0,total-int(b));end=min(int(b),total-1) if a and b else total-1
        if start>=total or end<start:return Response(status_code=416,headers=dict(headers,**{'Content-Range':f'bytes */{total}'}))
        return Response(content[start:end+1],status_code=206,media_type='audio/wav',headers=dict(headers,**{'Content-Range':f'bytes {start}-{end}/{total}'}))
    return Response(content,media_type='audio/wav',headers=headers)
