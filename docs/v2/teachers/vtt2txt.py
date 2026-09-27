import re,sys,html
def conv(path):
    out=[];prev=None
    for line in open(path,encoding='utf-8'):
        line=line.rstrip('\n')
        if not line.strip() or '-->' in line or line.startswith(('WEBVTT','Kind:','Language:','NOTE')) or re.match(r'^\d+$',line.strip()): continue
        t=re.sub(r'<[^>]+>','',line); t=html.unescape(t).strip()
        if not t or t==prev: continue
        # rolling auto-captions repeat previous line
        if out and out[-1]==t: continue
        out.append(t); prev=t
    # dedupe rolling overlaps
    txt=' '.join(out)
    txt=re.sub(r'\[[^\]]*\]','',txt)  # [MUSIC], [LAUGHTER]
    txt=re.sub(r'\s+',' ',txt)
    return txt
if __name__=='__main__':
    print(conv(sys.argv[1]))
