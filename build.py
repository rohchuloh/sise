"""국토교통부 실거래가를 받아 docs/ 에 시세 페이지를 만든다. 인증키는 환경변수 DATA_KEY 로만 받는다."""
import os,sys,json,re,time,shutil,socket,urllib.request,urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime,timezone,timedelta
from html import escape as e
from pathlib import Path
ROOT=Path(__file__).parent; OUT=ROOT/'docs'; NOW=datetime.now(timezone(timedelta(hours=9)))
BASE=os.environ.get('SITE_URL','https://sise.rohchuloh.com').rstrip('/')
GU='11740'  # 강동구
API={'trade':'https://apis.data.go.kr/1613000/RTMSDataSvcAptTradeDev/getRTMSDataSvcAptTradeDev',
     'rent':'https://apis.data.go.kr/1613000/RTMSDataSvcAptRent/getRTMSDataSvcAptRent'}
# 주소, 화면 이름, 법정동, 국토부 자료의 정확한 단지 이름, 개월
APTS=[('samsung','성내삼성','성내동','성내동삼성아파트',12),('hanyang','올림픽파크한양수자인','성내동','올림픽파크한양수자인',12),
      ('palace','래미안강동팰리스','천호동','래미안강동팰리스',12),('kolon','코오롱1차','성내동','코오롱(1차)',36),
      ('cheonhosamsung','천호삼성','천호동','천호동삼성아파트',12),('taeyoung','천호태영','천호동','천호태영아파트',12),
      ('epyeon','e편한세상1차','성내동','성내1차e-편한세상',36)]

def months(n):
    y,m=NOW.year,NOW.month
    for _ in range(n):
        yield f'{y}{m:02d}'; m-=1
        if m==0:y,m=y-1,12

# 잠깐 끊기면 다시 시도한다. 이 컴퓨터의 연결이 아예 막혔으면 probe()에서 바로 끝내고 다른 컴퓨터가 이어받는다
WAITS=[5,20,60,0]
class Miss(Exception): pass

def fetch(kind,ym,waits=WAITS):
    key=urllib.parse.unquote(os.environ['DATA_KEY'].strip()); rows=[]; page=1
    while True:
        q=urllib.parse.urlencode({'serviceKey':key,'LAWD_CD':GU,'DEAL_YMD':ym,'pageNo':page,'numOfRows':1000})
        for t,wait in enumerate(waits):
            try:
                root=ET.fromstring(urllib.request.urlopen(API[kind]+'?'+q,timeout=60).read())
                code=(root.findtext('.//resultCode') or '').strip()
                if code in('00','000'): break
                why=f'국토부 응답 오류 {code} {root.findtext(".//returnAuthMsg") or root.findtext(".//resultMsg") or ""}'
            except Exception as x: why=f'{type(x).__name__} {getattr(x,"code","")}'
            print(f'{kind} {ym} {t+1}번째 실패: {why}',flush=True)
            if t==len(waits)-1: raise Miss(f'{kind} {ym} 자료를 받지 못했습니다: {why}')
            time.sleep(wait)
        items=[{c.tag:(c.text or '').strip() for c in i} for i in root.iter('item')]
        rows+=items
        if not items or len(rows)>=int(root.findtext('.//totalCount') or 0): return rows
        page+=1

num=lambda s:int((s or '0').replace(',','') or 0)
def won(n):
    a,b=divmod(n,10000); return ' '.join(x for x in(f'{a}억' if a else '',f'{b:,}만' if b else '') if x) or '0'
def clean(x): return re.sub(r'\s','',x or '')

LOTS={('성내동','590'),('성내동','606'),('천호동','571'),('성내동','196-8'),('성내동','598'),('천호동','528')}
KEEP=('umdNm','aptNm','jibun','excluUseAr','floor','dealYear','dealMonth','dealDay','dealAmount','cdealType','dealingGbn','deposit','monthlyRent')

def probe():
    for t in range(3):
        try:
            socket.create_connection(('apis.data.go.kr',443),timeout=10).close(); return
        except OSError as x: why=type(x).__name__
        time.sleep(3)
    print(f'::warning::이 컴퓨터에서는 국토부 서버에 연결되지 않습니다({why}). 다른 컴퓨터로 넘깁니다.'); sys.exit(1)

def load():
    """최근 4개월은 매일 새로 받고, 그 전 자료는 저장해 둔 것을 쓰면서 하루 2개월씩 돌아가며 다시 확인한다"""
    f=OUT/'cache.json'; old=json.loads(f.read_text('utf-8')) if f.exists() else {}
    ids=[(kind,ym) for ym in months(max(a[4] for a in APTS)) for kind in API]; recent=set(months(4)); today=f'{NOW:%Y-%m-%d}'
    names={(a[2],a[3]) for a in APTS}; sig=sorted(a[0] for a in APTS)  # 단지를 추가하면 지난 자료도 다시 받는다
    old={k:v for k,v in old.items() if v.get('n')==sig}
    stale=sorted((i for i in ids if i[1] not in recent and '-'.join(i) in old),key=lambda i:old['-'.join(i)]['at'])[:4]
    new={}
    for i in ids:
        k='-'.join(i); have=old.get(k); must=i[1] in recent or not have
        if must or i in stale:
            try:
                rows=[{c:r[c] for c in KEEP if r.get(c)} for r in fetch(*i,WAITS if must else [0]) if (r.get('umdNm'),r.get('jibun')) in LOTS or (r.get('umdNm'),clean(r.get('aptNm'))) in names]
                new[k]={'at':today,'n':sig,'rows':rows}; continue
            except Miss as x:
                if must: print(f'::warning::{x}'); sys.exit(1)
        new[k]=have
    OUT.mkdir(exist_ok=True); f.write_text(json.dumps(new,ensure_ascii=False,separators=(',',':')),'utf-8')
    return [(i[0],i[1],r) for i in ids for r in new['-'.join(i)]['rows']]

def collect():
    probe(); rows=load()
    byname={(a[2],a[3]):a[0] for a in APTS}; lot={}; names={}; other={}
    # 전월세 자료는 이름이 다르게 적히기도 해서, 매매 자료에서 찾은 지번으로도 같은 단지를 찾는다
    for kind,_,r in rows:
        k=byname.get((r.get('umdNm'),clean(r.get('aptNm'))))
        if k:
            names.setdefault(k,set()).add(r['aptNm'])
            if kind=='trade' and r.get('jibun'): lot[(r['umdNm'],r['jibun'])]=k
    keep={a[0]:set(months(a[4])) for a in APTS}; deals=[]; seen=set()
    for kind,ym,r in rows:
        k=byname.get((r.get('umdNm'),clean(r.get('aptNm'))))
        if not k:
            k=lot.get((r.get('umdNm'),r.get('jibun')))
            if k: other.setdefault(k,set()).add(f"{kind}:{r.get('aptNm')}")
        if not k or r.get('cdealType')=='O' or ym not in keep[k]: continue
        mon=num(r.get('monthlyRent')); t='매매' if kind=='trade' else '월세' if mon else '전세'
        p=won(num(r.get('dealAmount') if kind=='trade' else r.get('deposit')))
        d=dict(k=k,t=t,area=float(r['excluUseAr']),floor=r.get('floor',''),price=f'{p} / {mon:,}만' if mon else p,
            date=f"{r['dealYear']}.{int(r['dealMonth']):02d}.{int(r['dealDay']):02d}",direct=r.get('dealingGbn')=='직거래')
        if t=='매매':  # 단지·면적·층·금액·날짜가 모두 같은 매매는 한 번만 보여준다
            same=(k,d['area'],d['floor'],p,d['date'])
            if same in seen: continue
            seen.add(same)
        deals.append(d)
    nm={a[0]:a[1] for a in APTS}
    log=['찾은 단지 이름: '+str({nm[k]:sorted(v) for k,v in names.items()}),'지번: '+str({f'{u} {j}':nm[k] for (u,j),k in lot.items()}),
         '지번으로 더 찾은 이름: '+str({nm[k]:sorted(v) for k,v in other.items()}),
         '건수: '+str({f'{nm[k]} {t}':sum(d['k']==k and d['t']==t for d in deals) for k in nm for t in('매매','전세','월세')})]
    OUT.mkdir(exist_ok=True); (OUT/'check.txt').write_text('\n'.join(log),'utf-8'); print('\n'.join(log))
    bad=[a[1] for a in APTS if a[0] not in names]
    if bad: print('::error::이름을 확인해야 하는 단지: '+', '.join(bad)); sys.exit(1)
    return sorted(deals,key=lambda d:d['date'],reverse=True)

def table(rows,t,all_):
    if not rows: return f'<div class="none">이 기간에 신고된 {t} 거래가 없습니다.</div>'
    nm={a[0]:a[1] for a in APTS}
    return '<table><thead><tr>'+('<th>단지</th>' if all_ else '')+f'<th>전용</th><th>층</th><th>{"보증금 / 월세" if t=="월세" else t+" 금액"}</th><th>계약일</th></tr></thead><tbody>'+''.join(
        '<tr>'+(f'<td>{e(nm[d["k"]])}</td>' if all_ else '')+f'<td>{d["area"]:g}㎡</td><td>{e(d["floor"])}</td><td class="p">{d["price"]}{" <small>직거래</small>" if d["direct"] else ""}</td><td>{d["date"][2:]}</td></tr>' for d in rows)+'</tbody></table>'

def page(k,name,m,deals,say):
    all_=k=='all'; mine=[d for d in deals if all_ or d['k']==k]; up='' if all_ else '../'
    title='성내동·강동역 아파트 실거래가' if all_ else f'{name} 실거래가'
    desc=f'{title} 매매·전세·월세. 국토교통부 자료를 매일 확인해 정리합니다. 강동역 3번 출구 도보 3분 청년공인중개사사무소.'
    tabs=''.join(f'<a href="{up}{"" if x=="all" else x+"/"}"{" aria-current=page" if x==k else ""}>{e(n)}</a>' for x,n in [('all','전체')]+[(a[0],a[1]) for a in APTS]).replace('href=""','href="./"')
    body=''
    for t in('매매','전세','월세'):
        r=[d for d in mine if d['t']==t]; n=len(r); lim=20 if all_ else 50
        body+=f'<h2>{"최근" if all_ else e(name)} {t} 거래</h2><p>최근 {m}개월 {n}건{f" 중 최근 {lim}건" if n>lim else ""}</p>{table(r[:lim],t,all_)}'
    note=f'<section class="say"><div class="in"><div><h2>노철오의 현장 한마디</h2><p>건국대 부동산석사<br>강원대 부동산박사과정<br>중앙일보 부동산자문위원</p></div><div class="box"><p>{e(say)}</p></div></div></section>' if say.strip() else ''
    url=f'{BASE}/' if all_ else f'{BASE}/{k}/'
    return f'''<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)} | 청년공인중개사사무소</title><meta name="description" content="{e(desc)}"><link rel="canonical" href="{url}">
<meta name="naver-site-verification" content="eb9792d3f23b6f4752d60f4554ee47033720e25e">
<meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(desc)}"><meta property="og:url" content="{url}">
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/pretendard@1.3.9/dist/web/static/pretendard.min.css"><link rel="stylesheet" href="{up}style.css"></head><body>
<header class="hd"><div class="in"><div class="top"><b><a href="https://www.rohchuloh.com/">청년공인중개사사무소 강동점</a></b><a href="tel:0225547114">02-554-7114</a></div>
<div class="hero"><a class="btn o" style="min-height:44px;padding:0 18px;margin-bottom:24px;border-radius:99px" href="https://www.rohchuloh.com/">← 홈페이지로</a><h1>{"성내동·강동역<br>아파트 실거래가" if all_ else e(name)+"<br>실거래가"}</h1><p>{NOW:%Y년 %-m월 %-d일} 국토교통부 자료로 확인했습니다.</p></div><nav class="tabs" aria-label="단지 선택">{tabs}</nav></div></header>
<main><section class="main in">{body}<p class="src">출처: 국토교통부 실거래가 공개시스템. 계약 후 30일 안에 신고하므로 최근 거래는 늦게 나타날 수 있고, 같은 평형도 동·층·향에 따라 가격이 다릅니다. 해제된 거래는 제외합니다.</p></section>{note}
<section class="cta"><div class="in"><div><h2>{"우리 집은 지금 얼마일까요?" if all_ else e(name)+", 지금 내놓으면 얼마일까요?"}</h2><p>이름 석 자 겁니다. 노철오가 직접 상담합니다.</p></div><div class="bs"><a class="btn" href="https://www.rohchuloh.com/#consult-list">우리 집 내놓기</a><a class="btn o" href="https://pf.kakao.com/_dEyqC/chat">카카오톡 상담</a><a class="btn o" href="https://www.rohchuloh.com/">홈페이지로</a></div></div></section></main>
<footer><div class="in">청년공인중개사사무소 강동점 · 대표 노철오 · 등록번호 11740-2017-00256<br>서울시 강동구 성내동 196-8, 코오롱상가 103호 · 02-554-7114</div></footer></body></html>'''

def main():
    deals=collect(); say=json.loads((ROOT/'한마디.json').read_text('utf-8'))
    OUT.mkdir(exist_ok=True); shutil.copy(ROOT/'style.css',OUT/'style.css')
    every=[d for d in deals if d['date'][:7].replace('.','') in set(months(12))]
    (OUT/'index.html').write_text(page('all','전체',12,every,say.get('all','')),'utf-8')
    for a in APTS:
        (OUT/a[0]).mkdir(exist_ok=True); (OUT/a[0]/'index.html').write_text(page(a[0],a[1],a[4],deals,say.get(a[0],'')),'utf-8')
    top=[]
    for a in APTS:  # 홈페이지 첫 화면용: 단지마다 최근 매매 1건
        d=next((d for d in deals if d['k']==a[0] and d['t']=='매매' and not d['direct']),None)
        if d: top.append(dict(id=a[0],name=a[1],area=d['area'],price=d['price'],date=d['date']))
    top.sort(key=lambda d:d['date'],reverse=True)
    (OUT/'latest.json').write_text(json.dumps(dict(updated=f'{NOW:%Y-%m-%d}',rows=top[:7]),ensure_ascii=False),'utf-8')
    urls=[BASE+'/']+[f'{BASE}/{a[0]}/' for a in APTS]
    (OUT/'sitemap.xml').write_text('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'+''.join(f'<url><loc>{u}</loc><lastmod>{NOW:%Y-%m-%d}</lastmod></url>' for u in urls)+'</urlset>','utf-8')
    (OUT/'robots.txt').write_text(f'User-agent: *\nAllow: /\nSitemap: {BASE}/sitemap.xml\n'); print('거래',len(deals),'건으로 페이지',len(APTS)+1,'개를 만들었습니다.')
if __name__=='__main__': main()
