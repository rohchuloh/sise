"""국토교통부 실거래가를 받아 docs/ 에 시세 페이지를 만든다. 인증키는 환경변수 DATA_KEY 로만 받는다."""
import os,sys,json,re,time,shutil,urllib.request,urllib.parse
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
      ('epyeon','e편한세상1차','성내동','성내1차e-편한세상',36)]

def months(n):
    y,m=NOW.year,NOW.month
    for _ in range(n):
        yield f'{y}{m:02d}'; m-=1
        if m==0:y,m=y-1,12

def fetch(kind,ym):
    key=urllib.parse.unquote(os.environ['DATA_KEY'].strip()); rows=[]; page=1
    while True:
        q=urllib.parse.urlencode({'serviceKey':key,'LAWD_CD':GU,'DEAL_YMD':ym,'pageNo':page,'numOfRows':1000})
        for t in range(3):
            try:
                root=ET.fromstring(urllib.request.urlopen(API[kind]+'?'+q,timeout=40).read()); break
            except Exception as x:
                if t==2: sys.exit(f'{kind} {ym} 자료를 받지 못했습니다: {type(x).__name__} {getattr(x,"code","")}')
                time.sleep(3*(t+1))
        code=(root.findtext('.//resultCode') or '').strip()
        if code not in('00','000'): sys.exit(f'{kind} {ym} 국토부 응답 오류: {code or "코드 없음"} {root.findtext(".//returnAuthMsg") or root.findtext(".//resultMsg") or ""}')
        items=[{c.tag:(c.text or '').strip() for c in i} for i in root.iter('item')]
        rows+=items
        if not items or len(rows)>=int(root.findtext('.//totalCount') or 0): return rows
        page+=1

num=lambda s:int((s or '0').replace(',','') or 0)
def won(n):
    a,b=divmod(n,10000); return ' '.join(x for x in(f'{a}억' if a else '',f'{b:,}만' if b else '') if x) or '0'
def clean(x): return re.sub(r'\s','',x or '')

def collect():
    rows=[(kind,ym,r) for ym in months(max(a[4] for a in APTS)) for kind in API for r in fetch(kind,ym)]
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
         '삼성이 들어간 전월세: '+str(sorted({(r.get('umdNm',''),r.get('jibun',''),r.get('aptNm','')) for kind,_,r in rows if kind=='rent' and '삼성' in r.get('aptNm','')})),
         '건수: '+str({f'{nm[k]} {t}':sum(d['k']==k and d['t']==t for d in deals) for k in nm for t in('매매','전세','월세')})]
    OUT.mkdir(exist_ok=True); (OUT/'check.txt').write_text('\n'.join(log),'utf-8'); print('\n'.join(log))
    bad=[a[1] for a in APTS if a[0] not in names]
    if bad: sys.exit('이름을 확인해야 하는 단지: '+', '.join(bad))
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
<meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(desc)}"><meta property="og:url" content="{url}">
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/pretendard@1.3.9/dist/web/static/pretendard.min.css"><link rel="stylesheet" href="{up}style.css"></head><body>
<header class="hd"><div class="in"><div class="top"><b><a href="https://www.rohchuloh.com/">청년공인중개사사무소 강동점</a></b><a href="tel:0225547114">02-554-7114</a></div>
<div class="hero"><h1>{"성내동·강동역<br>아파트 실거래가" if all_ else e(name)+"<br>실거래가"}</h1><p>{NOW:%Y년 %-m월 %-d일} 국토교통부 자료로 확인했습니다.</p></div><nav class="tabs" aria-label="단지 선택">{tabs}</nav></div></header>
<main><section class="main in">{body}<p class="src">출처: 국토교통부 실거래가 공개시스템. 계약 후 30일 안에 신고하므로 최근 거래는 늦게 나타날 수 있고, 같은 평형도 동·층·향에 따라 가격이 다릅니다. 해제된 거래는 제외합니다.</p></section>{note}
<section class="cta"><div class="in"><div><h2>{"우리 집은 지금 얼마일까요?" if all_ else e(name)+", 지금 내놓으면 얼마일까요?"}</h2><p>이름 석 자 겁니다. 노철오가 직접 상담합니다.</p></div><div class="bs"><a class="btn" href="https://www.rohchuloh.com/#consult-list">우리 집 내놓기</a><a class="btn o" href="https://pf.kakao.com/_dEyqC/chat">카카오톡 상담</a></div></div></section></main>
<footer><div class="in">청년공인중개사사무소 강동점 · 대표 노철오 · 등록번호 11740-2017-00256<br>서울시 강동구 성내동 196-8, 코오롱상가 103호 · 02-554-7114</div></footer></body></html>'''

def main():
    deals=collect(); say=json.loads((ROOT/'한마디.json').read_text('utf-8'))
    OUT.mkdir(exist_ok=True); shutil.copy(ROOT/'style.css',OUT/'style.css')
    every=[d for d in deals if d['date'][:7].replace('.','') in set(months(12))]
    (OUT/'index.html').write_text(page('all','전체',12,every,say.get('all','')),'utf-8')
    for a in APTS:
        (OUT/a[0]).mkdir(exist_ok=True); (OUT/a[0]/'index.html').write_text(page(a[0],a[1],a[4],deals,say.get(a[0],'')),'utf-8')
    urls=[BASE+'/']+[f'{BASE}/{a[0]}/' for a in APTS]
    (OUT/'sitemap.xml').write_text('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'+''.join(f'<url><loc>{u}</loc><lastmod>{NOW:%Y-%m-%d}</lastmod></url>' for u in urls)+'</urlset>','utf-8')
    (OUT/'robots.txt').write_text(f'User-agent: *\nAllow: /\nSitemap: {BASE}/sitemap.xml\n'); print('거래',len(deals),'건으로 페이지 6개를 만들었습니다.')
if __name__=='__main__': main()
