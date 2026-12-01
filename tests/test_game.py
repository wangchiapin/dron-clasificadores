# 量詞空戰測試：不改遊戲本檔。測試端把 three.js 換成本機檔、題庫 CSV 從本機送出（直接開 html 讀不到 data/），
# 並在載入時補一個「檢查用出入口」（只讀狀態、呼叫遊戲自己的函式），其餘用真的鍵盤、滑鼠、按鈕操作。
import sys, re, json, os, math
from playwright.sync_api import sync_playwright
import common
from common import *

R = Runner()
HERE = os.path.dirname(os.path.abspath(__file__))
SRC = open(os.path.join(HERE, '..', 'index.html'), encoding='utf-8').read()
MARK = '/* ---------- 開始 ---------- */'
assert SRC.count(MARK) == 1
HOOK = ("window.__dron={get state(){return state},get round(){return round},get score(){return score},get lives(){return lives},"
        "get correct(){return correct},get target(){return target},get curAns(){return curAns},get targets(){return targets},get qs(){return qs},"
        "get qT(){return qT},setQT(v){qT=v},get ammo(){return ammo},get reloadAt(){return reloadAt},get hintUsed(){return hintUsed},"
        "get gates(){return gates},get playT(){return playT},get gHead(){return gHead},get gFar(){return gFar},D,cfg,tilt,"
        "get MBANK(){return MBANK},get MPOOL(){return MPOOL},get SETS(){return SETS},get GROUPS(){return GROUPS},"
        "pickArena,buildArena,lineBlocked,groundH,wallDist,scopeLabel,get ring(){return hintRing},TOTAL,ARENA_N,HIT,TRAVEL,SPEEDS,GTURN,"
        "get hp(){return hp},setHP(v){hp=v},get guns(){return guns},get shells(){return shells},get warn(){return aaWarn},get stillT(){return stillT},setStill(v){stillT=v},"
        "get aaLast(){return aaLast},setAALast(v){aaLast=v},get picks(){return radarPicks},fireGun,pickRadar,AA_RANGE,AA_N,bgm,get actx(){return actx},say,endGame,bgmTick,bgmStart,jingle,endJingle,turnStep,stickL:L,get MPY(){return MPY},wordParts,setQ(i,m){target=MBANK[i];curAns=m;setPrompt()},setW(w){target=w;setPrompt()}};\n" + MARK)
PATCHED = SRC.replace(MARK, HOOK, 1)
# Chrome 不讓 file:// 頁面用 fetch 讀 file:// 檔，所以測試版把題庫網址換成假網址再由測試端送出（遊戲其餘程式不動）
assert PATCHED.count("await fetch(path, {cache:'no-cache'})") == 1
PATCHED = PATCHED.replace("await fetch(path, {cache:'no-cache'})", "await fetch('https://game.test/' + path, {cache:'no-cache'})")
# 測試瀏覽器用軟體繪圖，3D 畫面一秒只畫得出約 5 張，遊戲時間會變得很慢；測試版改成每 12 個畫面才真的畫一次（遊戲計算照常每個畫面跑）
assert PATCHED.count("update(dt, now); renderer.render(scene, camera);") == 1
PATCHED = PATCHED.replace("update(dt, now); renderer.render(scene, camera);", "update(dt, now); window.__rc=(window.__rc||0)+1; if (window.__rc % 12 === 0) renderer.render(scene, camera);")
# 高射炮會隨機扣血，其他項目的測試先讓它停火（window.__noAA），高射炮自己的測試再打開
assert PATCHED.count("if (!aaWarn && qT >= AA_START") == 1
PATCHED = PATCHED.replace("if (!aaWarn && qT >= AA_START", "if (!window.__noAA && !aaWarn && qT >= AA_START")
THREE = open('/tmp/pp/node_modules/three/build/three.module.js', encoding='utf-8').read()
DATA = {n: open(os.path.join(HERE, '..', 'data', n), encoding='utf-8').read() for n in ('classifiers.csv', 'measure-words.csv', 'words.csv')}
FLAGS = {'data': dict(DATA), 'status': {}}
CORS = {'access-control-allow-origin': '*'}

def route(r):
    u = r.request.url
    if u.startswith('file:'):
        base = u.split('?')[0]
        if base.endswith('/index.html'):
            return r.fulfill(status=200, content_type='text/html; charset=utf-8', body=PATCHED)
        return r.continue_()
    if u.startswith('https://game.test/'):
        base = u.split('?')[0]
        m = re.search(r'/data/([^/]+\.csv)$', base)
        if m:
            name = m.group(1)
            if FLAGS['status'].get(name): return r.fulfill(status=FLAGS['status'][name], body='', headers=CORS)
            return r.fulfill(status=200, content_type='text/csv; charset=utf-8', body=FLAGS['data'][name], headers=CORS)
        return r.abort()
    if 'three@0.160.0' in u:
        return r.fulfill(status=200, content_type='application/javascript', body=THREE, headers=CORS)
    if 'gstatic.com/firebasejs' in u:
        return r.fulfill(status=200, content_type='application/javascript', body=APP if 'firebase-app' in u else FS if 'firestore' in u else AUTH if 'auth' in u else '')
    r.abort()
common.route = route

VIS = "()=>[...document.querySelectorAll('#rdDots g')].map((g,i)=>g.style.display==='none'?-1:i).filter(i=>i>=0)"
def page(p, extra=None, width=900, height=480, wait=2500):
    return open_page(p, settings=None, width=width, height=height, wait=wait, extra_init='window.__noAA=true;' + (extra or ''))

# 讀題目框：每一欄 [上面的拼音, 下面的字, 樣式]
def prompt_cols(pg):
    return pg.evaluate("()=>[...document.querySelectorAll('#pz .rb')].map(b=>[b.querySelector('.rt').textContent,b.querySelector('.rc').textContent,b.className.replace('rb','').trim()])")
def chars(cols): return ''.join(c[1] for c in cols)
def J(pg, expr, arg=None): return pg.evaluate("a=>{const J=window.__dron;%s}" % expr, arg)
def wait_state(pg, st, ms=8000):
    pg.wait_for_function("s=>window.__dron.state===s", arg=st, timeout=ms)

def aim_at(pg, idx_expr):
    """把無人機放到目標前 30 公尺、同高度、正對著它（試 8 個方向，找沒被岩壁擋住的）"""
    return J(pg, """const t=J.targets.find(x=>x.m===a&&!x.dead)||J.targets.find(x=>x.m===a);if(!t)return null;const P=t.obj.position;
      for(let k=0;k<16;k++){const ang=k*Math.PI/8;const dx=P.x+Math.cos(ang)*30,dz=P.z+Math.sin(ang)*30;
        if(J.lineBlocked(dx,dz,P.x,P.z))continue;
        const D=J.D;D.x=dx;D.z=dz;D.y=P.y;D.vf=D.vs=D.vy=0;D.yaw=Math.atan2(P.x-dx,P.z-dz)+Math.PI;
        // 前方向量 (-sin yaw,-cos yaw) 要指向目標
        return {ok:true,ang:k}}
      return {ok:false}""", idx_expr)

def fire(pg, hit=True):
    """開火。打中時等到畫面出現回饋（子彈飛行用遊戲內時間，測試瀏覽器畫面慢時要等久一點）"""
    pg.keyboard.press('Space')
    if hit: pg.wait_for_function("document.getElementById('fb').classList.contains('show')", timeout=15000)
    pg.wait_for_timeout(150)

def hold(pg, key, gsec):
    """按住某個鍵，直到遊戲內時間過了 gsec 秒"""
    t0 = J(pg, "return J.playT"); pg.keyboard.down(key)
    pg.wait_for_function("window.__dron.playT>%f" % (t0 + gsec), timeout=30000); pg.keyboard.up(key)

def start(pg, mode='shoot', **opts):
    pg.evaluate("document.getElementById('menu').hidden=false")
    pg.click(f'#modes .chip[data-v="{mode}"]')
    pg.click('#go'); pg.wait_for_timeout(500)

with sync_playwright() as p:
    # ───── 1) 題庫載入與選單 ─────
    b, pg, errs = page(p)
    R.check(pg.is_enabled('#go') and pg.inner_text('#bankNote') == '', '題庫載入成功：開始鈕可按、沒有警告：%s' % pg.inner_text('#bankNote'))
    nb = J(pg, "return [J.MBANK.length,J.GROUPS.length,Object.keys(J.SETS).length,J.MPOOL.length]")
    R.check(nb[0] == 100 and nb[1] == 5 and nb[2] == 5, '量詞題 100、分類 5、主題 5：%s' % nb)
    R.check(pg.evaluate("document.querySelectorAll('#groups .chip').length") == 6 and pg.evaluate("document.querySelectorAll('#sets .chip').length") == 5, '選單：分類鈕 6（含全部）、主題鈕 5')
    R.check(pg.locator('#mwSel').count() == 0 and pg.locator('#shootOpts select').count() == 0 and '只練' not in pg.inner_text('#menu'), '選單沒有「只練某一個量詞」')
    R.check(pg.evaluate("document.getElementById('shootOpts').style.display") == 'block' and pg.evaluate("document.getElementById('gateOpts').style.display") == 'none', '預設玩法＝射擊：顯示量詞範圍')
    pg.click('#modes .chip[data-v="gate"]'); pg.wait_for_timeout(100)
    R.check(pg.evaluate("document.getElementById('gateOpts').style.display") == 'block' and pg.evaluate("document.getElementById('shootOpts').style.display") == 'none', '切到飛過門：顯示主題與速度')
    for sp in ('slow', 'mid', 'fast'):
        pg.click(f'#speeds .chip[data-v="{sp}"]'); R.check(J(pg, "return J.cfg.speed") == sp and 'on' in pg.get_attribute(f'#speeds .chip[data-v="{sp}"]', 'class'), f'速度鈕：{sp}')
    for k in J(pg, "return Object.keys(J.SETS)"):
        pg.click(f'#sets .chip[data-v="{k}"]'); R.check(J(pg, "return J.cfg.set") == k, f'主題鈕：{k}')
    pg.click('#modes .chip[data-v="shoot"]')
    for g in J(pg, "return J.GROUPS"):
        pg.click(f'#groups .chip[data-v="{g}"]'); R.check(J(pg, "return J.cfg.group") == g and 'on' in pg.get_attribute(f'#groups .chip[data-v="{g}"]', 'class'), f'分類鈕：{g}')
    pg.click('#groups .chip[data-v="all"]'); R.check(J(pg, "return J.cfg.group") == 'all' and pg.locator('#groups .chip.on').count() == 1, '點「全部」：回到全部量詞')
    pg.click('#ctrls .chip[data-v="tilt"]'); R.check(pg.evaluate("document.getElementById('tiltOpts').style.display") == 'flex', '選傾斜：出現反轉選項')
    pg.click('#ctrls .chip[data-v="stick"]'); R.check(pg.evaluate("document.getElementById('tiltOpts').style.display") == 'none', '選搖桿：隱藏')
    R.check(not errs, '沒有網頁錯誤 %s' % errs)
    b.close()

    # ───── 哪一手移動：右手／左手 ─────
    labels = "()=>[...document.querySelectorAll('.joy .l')].map(e=>e.textContent)"
    def push(pg, el, dx, dy):
        """用滑鼠真的推搖桿，回傳 [轉了多少, 高度變化, 前進速度, 平移速度]"""
        J(pg, "const D=J.D;D.x=0;D.z=0;D.y=40;D.yaw=0;D.vf=D.vs=D.vy=0")
        box = pg.locator(el).bounding_box(); x, y = box['x'] + box['width']/2, box['y'] + box['height']/2
        t0 = J(pg, "return J.playT"); pg.mouse.move(x, y); pg.mouse.down(); pg.mouse.move(x + dx*80, y + dy*80)
        pg.wait_for_function("window.__dron.playT>%f" % (t0 + 0.8), timeout=30000)
        out = J(pg, "const D=J.D;return [D.yaw,D.y-40,D.vf,D.vs]"); pg.mouse.up(); pg.wait_for_timeout(200)
        return out
    def only(out, i, sign):
        lim = [0.05, 0.5, 0.5, 0.5]
        return out[i]*sign > lim[i] and all(abs(v) < lim[k] for k, v in enumerate(out) if k != i)
    b, pg, errs = page(p)
    R.check(J(pg, "return J.cfg.layout") == 'drone' and pg.locator('#layouts .chip.on').get_attribute('data-v') == 'drone' and pg.is_visible('#layoutOpts'), '哪一手移動預設右手、選「搖桿」時看得到')
    pg.click('#ctrls .chip[data-v="tilt"]'); R.check(not pg.is_visible('#layoutOpts'), '傾斜模式：「哪一手移動」隱藏')
    pg.click('#ctrls .chip[data-v="stick"]'); R.check(pg.is_visible('#layoutOpts'), '切回搖桿：「哪一手移動」又出現')
    R.check(pg.locator('#layouts .chip').all_inner_texts() == ['右手\nDerecha', '左手\nIzquierda'] and '哪一手移動' in pg.inner_text('#layoutOpts'), '選項文字：右手／左手')
    for mode in ('shoot', 'gate'):
        for lay, turn, move, text in (('drone', '#ls', '#rs', ['升降 ・ 轉向', '前後 ・ 左右']), ('game', '#rs', '#ls', ['前後 ・ 左右', '轉向 ・ 升降'])):
            pg.evaluate("document.getElementById('menu').hidden=false")
            pg.click(f'#layouts .chip[data-v="{lay}"]'); start(pg, mode)
            tag = f'{mode}／{lay}'
            R.check(pg.evaluate(labels) == text, f'{tag}：搖桿文字 {pg.evaluate(labels)}')
            for el, dx, dy, i, sign, name in ((turn, 1, 0, 0, -1, '右轉'), (turn, 0, -1, 1, 1, '上升'), (move, 1, 0, 3, 1, '右移'), (move, 0, -1, 2, 1, '前進')):
                if mode == 'gate' and name == '前進': continue   # 飛過門自動前進
                o = push(pg, el, dx, dy)
                if mode == 'gate': o[2] = 0
                R.check(only(o, i, sign), f'{tag}：{el} {name} {[round(v, 2) for v in o]}')
    R.check(pg.evaluate("localStorage.getItem('dron.layout')") == 'game', '選擇有記下來')
    pg.reload(); pg.wait_for_timeout(2500)
    R.check(J(pg, "return J.cfg.layout") == 'game' and pg.locator('#layouts .chip.on').get_attribute('data-v') == 'game', '重新整理後仍是左手')
    R.check(not errs, '沒有網頁錯誤 %s' % errs)
    b.close()

    # ───── 2) 題庫壞掉／缺檔 ─────
    FLAGS['status'] = {'words.csv': 404}
    b, pg, errs = page(p)
    R.check(pg.is_disabled('#go') and '題庫載入失敗' in pg.inner_text('#bankNote'), '缺一個 CSV：開始鈕停用、顯示載入失敗：' + pg.inner_text('#bankNote')[:40])
    b.close(); FLAGS['status'] = {}
    bad = dict(DATA)
    bad['classifiers.csv'] = DATA['classifiers.csv'].rstrip('\n') + "\n動物,Animales,,x,y,隻,\n動物,Animales,怪,gua,raro,\n動物,Animales,新,xin,nuevo,咪,\n"
    bad['words.csv'] = DATA['words.csv'] + "植物,Plantas,花,huā,flor\n植物,Plantas,草,cǎo,hierba\n"
    FLAGS['data'] = bad
    b, pg, errs = page(p)
    note = pg.inner_text('#bankNote')
    R.check(pg.is_enabled('#go') and '缺資料' in note, '有缺欄位的列：略過並提醒：' + note[:60])
    R.check('不在 measure-words.csv' in note, '用到沒登記的量詞「咪」：提醒')
    R.check('少於 3 個詞' in note, '主題少於 3 個詞：略過並提醒')
    R.check('植物' not in J(pg, "return Object.keys(J.SETS)") and len(J(pg, "return Object.keys(J.SETS)")) == 5, '不足 3 詞的主題沒進選單')
    R.check(J(pg, "return J.MBANK.length") == 101 and J(pg, "return J.MBANK.some(i=>i.n==='怪')") is False, '缺量詞的題目略過、完整的新題收進來')
    b.close()
    FLAGS['data'] = dict(DATA)

    # ───── 3) 出題規則：每題只有一個標準答案、答案一定在場上（跑 40 次） ─────
    b, pg, errs = page(p)
    res = J(pg, """const out={bad:[],n:0,maxField:0,minField:99};
      for(const grp of ['all',...J.GROUPS]){ J.cfg.group=grp;
        for(let i=0;i<8;i++){ const {qs,field}=J.pickArena(); out.n++;
          out.maxField=Math.max(out.maxField,field.length);out.minField=Math.min(out.minField,field.length);
          if(qs.length!==10)out.bad.push(['題數',grp,qs.length]);
          if(new Set(field).size!==field.length)out.bad.push(['場上量詞重複',grp]);
          for(const q of qs){
            if(!field.includes(q.ans))out.bad.push(['答案不在場上',q.it.n,q.ans]);
            if(!q.it.a.includes(q.ans))out.bad.push(['答案不在正確清單',q.it.n]);
            const others=field.filter(m=>m!==q.ans&&(q.it.a.includes(m)||q.it.x.includes(m)));
            if(others.length)out.bad.push(['場上有也算對/不可當干擾項的量詞',q.it.n,others]);
          }}}
      J.cfg.group='all'; return out""")
    R.check(not res['bad'], f'{res["n"]} 次出題：10 題、答案都在場上、場上沒有「也說得通」的量詞：{res["bad"][:3]}')
    R.check(res['maxField'] <= 30 and res['minField'] >= 10, '場上量詞數 %d～%d（上限 30）' % (res['minField'], res['maxField']))
    sub = J(pg, """J.cfg.group='交通';const {qs}=J.pickArena();const r=qs.every(q=>q.it.g==='交通');J.cfg.group='all';return r""")
    R.check(sub, '選「交通」分類：題目全來自該分類')
    b.close()

    # ───── 4) 射擊玩法：真的開火 ─────
    b, pg, errs = page(p)
    start(pg, 'shoot')
    R.check(J(pg, "return [J.state,J.round,J.score,J.hp]") == ['play', 1, 0, 100] and pg.inner_text('#hpN') == '100' and pg.is_visible('#hpBar') and not pg.is_visible('#lf'), '開局：第 1 題、0 分、血量 100（血條取代 3 條命）')
    c = prompt_cols(pg)
    R.check(not pg.is_visible('#menu') and c[0][1] == '一' and c[1][1:] == ['', 'blank'] and chars(c[2:]) == J(pg, "return J.target.n"), '提示：一＿＋名詞 %s' % c)
    R.check(c[1][0] == J(pg, "return J.MPY[J.curAns]") and all(x[0] for x in c), '沒勾「顯示拼音」：題目每個字上面仍有拼音，空格上面是要填的量詞拼音')
    R.check(pg.inner_text('#ps') == J(pg, "return J.target.es"), '西文提示：' + pg.inner_text('#ps'))
    R.check(J(pg, "return J.targets.filter(t=>!t.dead).length") >= 10, '場上有量詞靶 %d 個' % J(pg, "return J.targets.length"))
    R.check(J(pg, "return J.targets.some(t=>t.gnd)") and J(pg, "return J.targets.some(t=>!t.gnd)"), '一半立在地面、一半在空中')
    R.check(pg.inner_text('#ammo').count('●') == 6, '彈匣 6 發')
    # 答對
    a = aim_at(pg, J(pg, "return J.curAns")); R.check(a and a['ok'], '找到不被擋住的射擊位置')
    pg.wait_for_timeout(200); fire(pg)
    R.check(J(pg, "return [J.score,J.correct,J.hp]") == [100, 1, 100], '射中正確量詞：+100、答對 1、滿血不超過 100：%s' % J(pg, "return [J.score,J.correct,J.hp]"))
    R.check('good' in (pg.get_attribute('#fb', 'class') or ''), '顯示答對回饋：' + pg.inner_text('#fb').replace('\n', ' ')[:30])
    R.check(pg.inner_text('#ammo').count('●') == 5, '彈匣少一發')
    pg.wait_for_timeout(2300)
    R.check(J(pg, "return J.round") == 2 and J(pg, "return J.state") == 'play', '答對後自動換第 2 題')
    # 射錯
    wrong = J(pg, "const t=J.targets.find(x=>!x.dead&&!J.target.a.includes(x.m));return t.m")
    a = aim_at(pg, wrong); pg.wait_for_timeout(200); fire(pg)
    R.check(J(pg, "return [J.score,J.hp]") == [100, 80] and pg.inner_text('#hpN') == '80', '射中錯的量詞：血 −20、不加分：%s' % J(pg, "return [J.score,J.hp]"))
    R.check('bad' in (pg.get_attribute('#fb', 'class') or '') and '正確是' in pg.inner_text('#fb'), '顯示射錯回饋與正確答案')
    R.check(J(pg, "return !!J.ring"), '射錯後正確量詞出現提示圈')
    R.check(J(pg, "return J.state") == 'fb', '回饋時間內不能再射（鎖定）')
    sc0 = J(pg, "return [J.score,J.hp]"); fire(pg, hit=False)
    R.check(J(pg, "return [J.score,J.hp]") == sc0, '回饋期間按射擊：沒有作用')
    pg.wait_for_timeout(3300)
    R.check(J(pg, "return J.round") == 3, '回饋結束換第 3 題')
    # 提示：20 秒
    J(pg, "J.setQT(19.95)"); pg.wait_for_function("window.__dron.hintUsed", timeout=10000); pg.wait_for_timeout(300)
    R.check(J(pg, "return J.hintUsed"), '20 秒沒找到：進入提示狀態（該題只得 50 分）')
    R.check(pg.evaluate(VIS) == [J(pg, "return J.picks.findIndex(t=>t.m===J.curAns)")] and J(pg, "return !!J.ring"), '提示：雷達只剩正確的那一點＋提示圈')
    R.check(pg.locator('#hintA').count() == 0, '舊的方向箭頭已拿掉')
    aim_at(pg, J(pg, "return J.curAns")); pg.wait_for_timeout(200); fire(pg)
    R.check(J(pg, "return J.score") == 150, '有用提示答對只得 50 分：%s' % J(pg, "return J.score"))
    pg.wait_for_timeout(2300)
    # 沒打中任何東西：不判定
    J(pg, "const D=J.D;D.y=60;D.x=0;D.z=0;D.yaw=0")
    s0 = J(pg, "return [J.score,J.hp,J.state]"); fire(pg, hit=False); pg.wait_for_timeout(1500)
    R.check(J(pg, "return [J.score,J.hp,J.state]") == s0, '打空：不扣分、不扣血、仍可作答')
    R.check(not errs, '沒有網頁錯誤 %s' % errs)
    b.close()

    # 彈匣與換彈
    b, pg, errs = page(p)
    start(pg, 'shoot')
    J(pg, "const D=J.D;D.y=60;D.x=0;D.z=0;D.yaw=0")
    for i in range(6): pg.keyboard.press('Space'); pg.wait_for_timeout(60)
    R.check(J(pg, "return J.ammo") == 0 and pg.inner_text('#ammo') == 'RELOAD…', '打完 6 發：自動換彈')
    pg.keyboard.press('Space'); pg.wait_for_timeout(50)
    R.check(J(pg, "return J.ammo") == 0, '換彈中不能射')
    pg.wait_for_timeout(1700)
    R.check(J(pg, "return J.ammo") == 6 and '●●●●●●' == pg.inner_text('#ammo'), '約 1.4 秒後補滿')
    pg.keyboard.press('Space'); pg.wait_for_timeout(60)
    pg.keyboard.press('r'); pg.wait_for_timeout(100)
    R.check(pg.inner_text('#ammo') == 'RELOAD…', '按 R 手動換彈')
    pg.wait_for_timeout(1700)
    pg.keyboard.press('r'); pg.wait_for_timeout(100)
    R.check(pg.inner_text('#ammo') == '●●●●●●', '滿彈時按 R 沒有作用')
    # 滑鼠與「射擊」鈕也能射
    pg.mouse.click(450, 240); pg.wait_for_timeout(100)
    R.check(J(pg, "return J.ammo") == 5, '電腦滑鼠點畫面射擊')
    pg.dispatch_event('#c', 'pointerdown', {'pointerType': 'touch'}); pg.wait_for_timeout(100)
    R.check(J(pg, "return J.ammo") == 5, '手機觸控點畫面不會射擊')
    pg.dispatch_event('#c', 'pointerdown', {'pointerType': 'pen'}); pg.wait_for_timeout(100)
    R.check(J(pg, "return J.ammo") == 5, '手寫筆點畫面不會射擊')
    pg.dispatch_event('#fire', 'pointerdown', {'pointerType': 'touch'}); pg.wait_for_timeout(100)
    R.check(J(pg, "return J.ammo") == 4, '手機按「射擊」鈕射擊')
    b.close()

    # 全部答對 → 任務完成
    b, pg, errs = page(p)
    start(pg, 'shoot')
    for i in range(10):
        wait_state(pg, 'play', 6000)
        aim_at(pg, J(pg, "return J.curAns")); pg.wait_for_timeout(120); fire(pg)
        pg.wait_for_timeout(2200)
    wait_state(pg, 'end', 6000)
    R.check(pg.inner_text('#endT') == '任務完成！' and pg.inner_text('#endS') == '1000', '10 題全對：任務完成、1000 分')
    R.check(J(pg, "return J.jingle.win") is True, '真的打完 10 題：播的是勝利配樂')
    R.check('答對 10 / 10' in pg.inner_text('#endC') and '全部量詞' in pg.inner_text('#endC'), '結算：' + pg.inner_text('#endC'))
    R.check('保留所有權利' in pg.inner_text('#end .cpr') and 'Todos los derechos reservados' in pg.inner_text('#end .cpr') and pg.is_visible('#end .cpr'), '結算畫面有版權聲明')
    pg.click('#again'); pg.wait_for_timeout(500)
    R.check(J(pg, "return [J.state,J.round,J.score,J.hp]") == ['play', 1, 0, 100] and not pg.is_visible('#end'), '再玩一次：歸零重來、血量回滿')
    pg.click('#menuBtn'); pg.wait_for_timeout(200)
    R.check(pg.is_visible('#menu') and J(pg, "return J.state") == 'menu', '遊戲中按選單：回選單')
    pg.locator('#menu .cpr').scroll_into_view_if_needed(); pg.wait_for_timeout(100)
    bx = pg.locator('#menu .cpr').bounding_box(); vp = pg.viewport_size
    R.check('© 2026 @cadadiaunosminutos_ben_chino' in pg.inner_text('#menu .cpr') and bx and bx['y'] >= 0 and bx['y'] + bx['height'] <= vp['height'] and bx['x'] >= 0 and bx['x'] + bx['width'] <= vp['width'], '選單捲到底看得到版權聲明（沒超出畫面）')
    pg.click('#groups .chip[data-v="動物"]'); pg.click('#go'); pg.wait_for_timeout(500)
    R.check(J(pg, "return J.qs.every(q=>q.it.g==='動物')"), '選單改成「動物」後開始：題目都是動物')
    R.check(not errs, '沒有網頁錯誤 %s' % errs)
    b.close()

    # 五次射錯 → 任務失敗
    b, pg, errs = page(p)
    start(pg, 'shoot')
    for i in range(5):
        wait_state(pg, 'play', 6000)
        if i == 4: R.check(J(pg, "return J.hp") == 20 and 'low' in pg.get_attribute('#hpW', 'class'), '射錯四次：剩 20、血條變紅，還沒結束')
        wrong = J(pg, "return J.targets.find(x=>!x.dead&&!J.target.a.includes(x.m)).m")
        aim_at(pg, wrong); pg.wait_for_timeout(120); fire(pg)
        pg.wait_for_timeout(3300)
    wait_state(pg, 'end', 6000)
    R.check(pg.inner_text('#endT') == '任務失敗' and pg.inner_text('#endS') == '0', '五次射錯：任務失敗')
    R.check(J(pg, "return J.jingle.win") is False, '真的血量歸零：播的是戰敗配樂')
    pg.click('#toMenu'); R.check(pg.is_visible('#menu') and not pg.is_visible('#end'), '結算畫面「回選單」')
    b.close()

    # ───── 5) 飛過門 ─────
    b, pg, errs = page(p)
    start(pg, 'gate')
    R.check(J(pg, "return [J.state,J.round,J.gates.length]") == ['play', 1, 3], '開局：3 個門')
    g = J(pg, "return J.gates.map(g=>({w:g.word.zh,air:g.air,x:g.obj.position.x,y:g.obj.position.y,z:g.obj.position.z}))")
    tz = J(pg, "return J.target.zh")
    R.check(sorted(set(x['w'] for x in g)) == sorted(x['w'] for x in g) and tz in [x['w'] for x in g], '三個門詞不同、其中一個是題目：' + tz)
    R.check(all(125 < math.hypot(x['x'], x['z'] - 6) < 175 for x in g), '門在前方 130～170 公尺')
    c = prompt_cols(pg); tp = J(pg, "return J.target.py")
    R.check(chars(c) == f'飛過「{tz}」' and ''.join(x[0] for x in c) == tp.replace(' ', '') and [x[1] for x in c if x[0]] == list(tz), '提示：飛過「詞」，詞的每個字上面有拼音 %s' % c)
    R.check(not pg.is_visible('#fire') and not pg.is_visible('#ammoP'), '飛過門：沒有射擊鈕與彈匣')
    # 自動前進速度
    for sp, v in (('slow', 10), ('mid', 14), ('fast', 20)):
        b2, pg2, e2 = page(p)
        pg2.click('#modes .chip[data-v="gate"]'); pg2.click(f'#speeds .chip[data-v="{sp}"]'); pg2.click('#go'); pg2.wait_for_timeout(300)
        pg2.wait_for_function("window.__dron.playT>1.5", timeout=30000)
        z0 = J(pg2, "return [J.D.x,J.D.z,J.playT]"); pg2.wait_for_function("window.__dron.playT>%f" % (z0[2] + 1.5), timeout=30000); z1 = J(pg2, "return [J.D.x,J.D.z,J.playT]")
        d = math.hypot(z1[0] - z0[0], z1[1] - z0[1]) / (z1[2] - z0[2])
        R.check(0.55 * v < d < 1.1 * v, f'速度「{sp}」：每秒約 {d:.1f} 公尺（設定 {v}）')
        b2.close()
    # 不能回頭：按 S 沒有後退；轉向限制 ±60°（先重開一局，避免前面等待時無人機已自己飛過頭）
    pg.click('#menuBtn'); pg.click('#go'); pg.wait_for_timeout(300)
    y0 = J(pg, "return J.D.yaw"); pg.keyboard.down('ArrowLeft'); t0 = J(pg, "return J.playT"); pg.wait_for_function("window.__dron.playT>%f" % (t0 + 1.6), timeout=30000); pg.keyboard.up('ArrowLeft')
    dy = J(pg, "return Math.abs(J.D.yaw-J.gHead)")
    R.check(dy <= 1.0471976 + 0.01 and dy > 0.9, '一直往左轉：最多轉到 60°（%.2f rad）' % dy)
    # 錯過
    J(pg, "const D=J.D;const f=[-Math.sin(J.gHead),-Math.cos(J.gHead)];D.x+=f[0]*(J.gFar+40);D.z+=f[1]*(J.gFar+40)"); pg.wait_for_timeout(300)
    R.check(J(pg, "return [J.state,J.score,J.lives]") == ['fb', 0, 3] and '錯過答題機會' in pg.inner_text('#fb'), '飛過最遠的門還沒選：錯過，不扣命不加分')
    try: pg.wait_for_function("window.__dron.round===2&&window.__dron.state==='play'", timeout=15000); ok2 = True
    except Exception: ok2 = False
    R.check(ok2, '自動換下一題：%s' % J(pg, "return [J.state,J.round,J.lives]"))
    # 飛錯
    def fly_through(word_ok):
        info = J(pg, """const g=J.gates.find(g=>(J.target.zh===g.word.zh)===a);const o=g.obj;
          const v=o.localToWorld(new (o.position.constructor)(0,0,6));const v2=o.localToWorld(new (o.position.constructor)(0,0,-6));return [v.x,v.y,v.z,v2.x,v2.y,v2.z]""", word_ok)
        J(pg, "const D=J.D;D.x=a[0];D.y=a[1];D.z=a[2];D.vf=D.vs=D.vy=0", info[:3]); pg.wait_for_timeout(120)
        J(pg, "const D=J.D;D.x=a[0];D.y=a[1];D.z=a[2]", info[3:]); pg.wait_for_timeout(250)
    fly_through(False)
    R.check(J(pg, "return [J.score,J.lives]") == [0, 2] and '飛錯了' in pg.inner_text('#fb'), '飛過錯的門：命 −1、不加分')
    pg.wait_for_timeout(2200)
    fly_through(True)
    R.check(J(pg, "return [J.score,J.correct]") == [100, 1] and '答對了' in pg.inner_text('#fb'), '飛過對的門：+100')
    R.check(not errs, '沒有網頁錯誤 %s' % errs)
    b.close()

    # 飛過門打完 10 題
    b, pg, errs = page(p)
    start(pg, 'gate')
    for i in range(10):
        wait_state(pg, 'play', 6000)
        info = J(pg, """const g=J.gates.find(g=>J.target.zh===g.word.zh);const o=g.obj;const V=o.position.constructor;
          const v=o.localToWorld(new V(0,0,6));const v2=o.localToWorld(new V(0,0,-6));return [v.x,v.y,v.z,v2.x,v2.y,v2.z]""")
        J(pg, "const D=J.D;D.x=a[0];D.y=a[1];D.z=a[2]", info[:3]); pg.wait_for_timeout(120)
        J(pg, "const D=J.D;D.x=a[0];D.y=a[1];D.z=a[2]", info[3:]); pg.wait_for_timeout(2100)
    wait_state(pg, 'end', 6000)
    R.check(pg.inner_text('#endT') == '任務完成！' and pg.inner_text('#endS') == '1000', '飛過門 10 題全對：1000 分')
    R.check(J(pg, "return Object.keys(J.SETS)")[0] in pg.inner_text('#endC'), '結算顯示主題：' + pg.inner_text('#endC'))
    b.close()

    # 三個主題的詞：題目一定來自所選主題
    for k in ('交通', '動物', '水果', '顏色', '食物'):
        b, pg, errs = page(p)
        pg.click('#modes .chip[data-v="gate"]'); pg.click(f'#sets .chip[data-v="{k}"]'); pg.click('#go'); pg.wait_for_timeout(400)
        ok = J(pg, "return J.gates.every(g=>J.SETS[J.cfg.set].w.includes(g.word))")
        R.check(ok and J(pg, "return J.cfg.set") == k, f'主題「{k}」：3 個門的詞都來自該主題')
        b.close()

    # ───── 6) 選項：拼音、聽力模式 ─────
    b, pg, errs = page(p)
    pg.check('#optPy'); start(pg, 'shoot')
    c = prompt_cols(pg)
    R.check(J(pg, "return J.cfg.pinyin") is True and ''.join(x[0] for x in c[2:]) == J(pg, "return J.target.py").replace(' ', '') and c[1][0] != '', '勾「顯示拼音」：題目一樣是每個字上面有拼音 %s' % c)
    b.close()
    b, pg, errs = page(p)
    pg.check('#optListen'); start(pg, 'shoot')
    c = prompt_cols(pg)
    R.check([x[1] for x in c] == ['一', '', '？'] and c[0][0] in ('yí', 'yì') and c[1][0] == J(pg, "return J.MPY[J.curAns]") and c[2][0] == '' and pg.inner_text('#ps') != J(pg, "return J.target.es"), '聽力模式：只有一和量詞拼音，名詞是「？」 %s' % c)
    sp = pg.evaluate("window.__spoken.map(s=>s.text)")
    R.check(J(pg, "return J.target.n") in sp, '聽力模式：念出名詞「%s」' % J(pg, "return J.target.n"))
    sp0 = pg.evaluate("window.__spoken.length")
    aim_at(pg, J(pg, "return J.curAns")); pg.wait_for_timeout(150); fire(pg)
    sp2 = pg.evaluate("window.__spoken.map(s=>s.text)")
    c = prompt_cols(pg)
    R.check([x[1] for x in c] == ['一', J(pg, "return J.curAns"), '？'] and c[2][0] == '', '聽力模式作答後：填進量詞，名詞仍不顯示 %s' % c)
    R.check(any(s.startswith('一') and J(pg, "return J.target.n") in s for s in sp2[sp0:]), '射完後念出完整答案：%s' % sp2[sp0:])
    pg.click('#spk'); R.check(pg.evaluate("window.__spoken.at(-1).text") == J(pg, "return J.target.n"), '喇叭鈕：重念名詞')
    R.check(all(abs(s['rate'] - 0.85) < 1e-6 and s['lang'] == 'zh-TW' for s in pg.evaluate("window.__spoken.filter(s=>s.text)")), '念的語言 zh-TW、速度 0.85')
    b.close()
    b, pg, errs = page(p)
    pg.check('#optListen'); pg.click('#modes .chip[data-v="gate"]'); pg.click('#go'); pg.wait_for_timeout(400)
    R.check(pg.inner_text('#pz').strip() == '聽，然後飛過正確的字' and not prompt_cols(pg) and J(pg, "return J.target.zh") in pg.evaluate("window.__spoken.map(s=>s.text)"), '飛過門聽力：不顯示題目、念出詞語')
    b.close()
    # 找不到中文語音／瀏覽器不能朗讀
    b, pg, errs = page(p, extra="Object.defineProperty(window,'speechSynthesis',{get(){return {getVoices:()=>[],speak(){},cancel(){}}},configurable:true});")
    R.check('找不到中文語音' in pg.inner_text('#voiceNote'), '沒有中文聲音：提示 ' + pg.inner_text('#voiceNote'))
    b.close()
    b, pg, errs = page(p, extra="Object.defineProperty(window,'speechSynthesis',{get(){return {getVoices:()=>[{lang:'zh-CN',name:'x'}],speak(){},cancel(){}}},configurable:true});")
    R.check('口音可能不是台灣' in pg.inner_text('#voiceNote'), '只有大陸中文聲音：提示口音')
    b.close()

    # ───── 7) 傾斜操作 ─────
    b, pg, errs = page(p, extra="window.DeviceOrientationEvent=function(){};")
    pg.click('#ctrls .chip[data-v="tilt"]'); start(pg, 'shoot')
    R.check(J(pg, "return J.cfg.ctrl") == 'tilt' and not pg.is_visible('#rs') and pg.is_visible('#calib'), '傾斜：右搖桿隱藏、出現校準鈕')
    pg.wait_for_timeout(2800)
    R.check(J(pg, "return J.cfg.ctrl") == 'stick' and pg.is_visible('#rs') and '沒偵測到傾斜感應' in pg.inner_text('#toast'), '2.5 秒收不到感應資料：自動改回搖桿並提示')
    b.close()
    b, pg, errs = page(p, extra="window.DeviceOrientationEvent=function(){};")
    pg.click('#ctrls .chip[data-v="tilt"]'); start(pg, 'shoot')
    ev = "window.dispatchEvent(Object.assign(new Event('deviceorientation'),{beta:%s,gamma:%s}))"
    pg.evaluate(ev % (0, 0)); pg.wait_for_timeout(100)
    R.check(J(pg, "return J.tilt.got"), '收到傾斜資料')
    pg.evaluate(ev % (-30, 0)); pg.wait_for_timeout(100)    # 螢幕直放：p=-beta
    f1 = J(pg, "return J.tilt.f"); R.check(f1 > 0.2, '往前傾：前進量為正（%.2f）' % f1)
    pg.evaluate(ev % (0, 25)); pg.wait_for_timeout(100)
    r1 = J(pg, "return J.tilt.r"); R.check(r1 > 0.2, '往右傾：橫移量為正（%.2f）' % r1)
    pg.evaluate(ev % (0, 1.5)); pg.wait_for_timeout(100)
    R.check(J(pg, "return J.tilt.r") == 0, '小角度在死區內：不動')
    pg.evaluate(ev % (20, 0)); pg.click('#calib'); pg.evaluate(ev % (20, 0)); pg.wait_for_timeout(100)
    R.check(J(pg, "return J.tilt.f") == 0, '按「校準」：目前姿勢當作中立')
    pg.evaluate(ev % (-30, 0)); pg.wait_for_timeout(1200)
    R.check(J(pg, "return J.D.vf") != 0, '傾斜真的讓無人機動起來')
    J(pg, "J.cfg.layout='game';J.D.yaw=0")
    box = pg.locator('#ls').bounding_box(); x, y = box['x'] + box['width']/2, box['y'] + box['height']/2
    pg.mouse.move(x, y); pg.mouse.down(); pg.mouse.move(x + 80, y); pg.wait_for_function("window.__dron.D.yaw<-0.05", timeout=30000); pg.mouse.up()
    R.check(pg.inner_text('#ls .l') == '升降 ・ 轉向', '傾斜模式不受「左手」影響：左搖桿仍管轉向')
    b.close()
    b, pg, errs = page(p, extra="window.DeviceOrientationEvent=function(){};")
    pg.click('#ctrls .chip[data-v="tilt"]'); pg.check('#optInvF'); pg.check('#optInvR'); start(pg, 'shoot')
    pg.evaluate(ev % (0, 0)); pg.evaluate(ev % (-30, 25)); pg.wait_for_timeout(100)
    R.check(J(pg, "return J.tilt.f") < -0.2 and J(pg, "return J.tilt.r") < -0.2, '前後／左右反轉：方向相反')
    b.close()
    b, pg, errs = page(p, extra="delete window.DeviceOrientationEvent;")
    pg.click('#ctrls .chip[data-v="tilt"]'); start(pg, 'shoot')
    R.check(J(pg, "return J.cfg.ctrl") == 'stick' and '改用搖桿' in pg.inner_text('#toast'), '裝置沒有傾斜功能：直接改搖桿')
    b.close()

    # ───── 8) 鍵盤操作 ─────
    b, pg, errs = page(p)
    start(pg, 'shoot')
    J(pg, "J.D.x=0;J.D.z=0;J.D.y=30;J.D.yaw=0")
    hold(pg, 'w', 0.9)
    R.check(J(pg, "return J.D.z") < -2, 'W 往前')
    z1 = J(pg, "return J.D.z"); hold(pg, 's', 1.5)
    R.check(J(pg, "return J.D.z") > z1, 'S 往後')
    x0 = J(pg, "return J.D.x"); hold(pg, 'd', 0.9)
    R.check(J(pg, "return J.D.x") > x0 + 1, 'D 往右')
    x1 = J(pg, "return J.D.x"); hold(pg, 'a', 1.2)
    R.check(J(pg, "return J.D.x") < x1, 'A 往左')
    y0 = J(pg, "return J.D.y"); hold(pg, 'ArrowUp', 0.7)
    R.check(J(pg, "return J.D.y") > y0 + 1, '↑ 升高')
    y1 = J(pg, "return J.D.y"); hold(pg, 'ArrowDown', 0.9)
    R.check(J(pg, "return J.D.y") < y1 - 1, '↓ 下降')
    w0 = J(pg, "return J.D.yaw"); hold(pg, 'ArrowRight', 0.5)
    R.check(J(pg, "return J.D.yaw") < w0 - 0.2, '→ 向右轉')
    w1 = J(pg, "return J.D.yaw"); hold(pg, 'q', 0.5)
    R.check(J(pg, "return J.D.yaw") > w1 + 0.2, 'Q 向左轉（E 反向）')
    # 轉向：剛按下慢、按住才加快
    TS = "const run=(sec,dt,x=1)=>{J.turnStep(0,dt);let s=0;for(let i=0;i<Math.round(sec/dt);i++)s+=J.turnStep(x,dt);return s*180/Math.PI};"
    v = J(pg, TS + "return [0.1,0.3,0.6,1.6].map(t=>run(t,1/60))")
    R.check(1.2 < v[0] < 2 and 5.5 < v[1] < 7 and 21 < v[2] < 23.5 and 100 < v[3] < 104, '按 0.1／0.3／0.6／1.6 秒約轉 1.5／6／22／102 度：%s' % [round(a, 1) for a in v])
    v30 = J(pg, TS + "return [0.1,0.3,0.6,1.6].map(t=>run(t,1/30))")
    R.check(all(abs(a - b) < 0.6 for a, b in zip(v, v30)), '手機畫面速度不同，轉的角度一樣：%s' % [round(a, 1) for a in v30])
    r = J(pg, TS + "run(1,1/60);const back=J.turnStep(-1,1/60);J.turnStep(0,1/60);const again=J.turnStep(1,1/60);const sum=run(0.1,1/60)+run(0.1,1/60);return [back*60*180/Math.PI,again*60*180/Math.PI,sum]")
    R.check(-17 < r[0] < -14 and 14 < r[1] < 17 and r[2] < 4, '換方向、放開再按：都從慢速開始；連點兩下只轉約 3 度 %s' % [round(a, 1) for a in r])
    pg.wait_for_timeout(200)
    def tap(key):
        J(pg, "J.D.yaw=0"); a_ = J(pg, "return [J.D.yaw,J.playT]"); hold(pg, key, 0.1); pg.wait_for_timeout(100); b_ = J(pg, "return [J.D.yaw,J.playT]")
        return abs(b_[0] - a_[0]) * 180 / math.pi
    taps = [tap('ArrowRight'), tap('ArrowLeft'), tap('ArrowRight')]
    R.check(all(0 < t < 7 for t in taps), '真的輕點鍵盤：每次只轉一點點（度）%s' % [round(t, 1) for t in taps])
    def stick_rate(x):
        J(pg, "J.stickL.x=a", x); t0 = J(pg, "return J.playT"); pg.wait_for_function("window.__dron.playT>%f" % (t0 + 0.9), timeout=30000)
        a_ = J(pg, "return [J.D.yaw,J.playT]"); pg.wait_for_function("window.__dron.playT>%f" % (a_[1] + 0.8), timeout=30000); b_ = J(pg, "return [J.D.yaw,J.playT]"); J(pg, "J.stickL.x=0"); pg.wait_for_timeout(200)
        return -(b_[0] - a_[0]) * 180 / math.pi / (b_[1] - a_[1])
    sr = [stick_rate(1), stick_rate(0.5), stick_rate(-0.5)]
    R.check(76 < sr[0] < 84 and 18 < sr[1] < 22 and -22 < sr[2] < -18, '搖桿推到底約每秒 80 度、推一半約 20 度：%s' % [round(a, 1) for a in sr])
    J(pg, "J.D.y=200"); pg.wait_for_timeout(200); R.check(J(pg, "return J.D.y") <= 70.01, '高度上限 70 公尺')
    J(pg, "J.D.y=-50"); pg.wait_for_timeout(200); R.check(J(pg, "return J.D.y") >= 1.4, '不能穿到地面以下')
    R.check(not errs, '沒有網頁錯誤 %s' % errs)
    b.close()

    # ───── 9) 速度上限 ─────
    for mode, lim in (('shoot', {'w': ('vf', 28), 's': ('vf', -14), 'd': ('vs', 16), 'ArrowUp': ('vy', 12)}),
                      ('gate', {'d': ('vs', 10), 'ArrowUp': ('vy', 8)})):
        b, pg, errs = page(p)
        start(pg, mode)
        for key, (v, want) in lim.items():
            J(pg, "const D=J.D;D.x=0;D.z=0;D.y=%s;D.yaw=0;D.vf=D.vs=D.vy=0" % (5 if key == 'ArrowUp' else 55))
            if mode == 'gate' and key == 'd': pg.click('#menuBtn'); pg.click('#go'); pg.wait_for_timeout(200); J(pg, "J.D.y=55")
            t0 = J(pg, "return J.playT"); pg.keyboard.down(key)
            pg.wait_for_function("window.__dron.playT>%f" % (t0 + 1.7), timeout=30000)
            got = J(pg, "return J.D.%s" % v); kmh = pg.inner_text('#spd'); pg.keyboard.up(key)
            R.check(abs(got - want) < abs(want)*0.03 + 0.1, f'{mode} 按 {key}：速度上限 {want}（實際 {got:.1f}，畫面 {kmh}）')
        b.close()

    # ───── 10) 雷達與版面 ─────
    b, pg, errs = page(p)
    start(pg, 'shoot')
    stats = {'n': set(), 'one': True, 'pos': set()}
    for k in range(30):
        pg.click('#menuBtn'); pg.click('#go'); pg.wait_for_timeout(60)
        r = J(pg, "return {n:J.picks.length,uniq:new Set(J.picks).size,ok:J.picks.filter(t=>J.target.a.includes(t.m)).map(t=>t.m),ans:J.curAns,i:J.picks.findIndex(t=>t.m===J.curAns)}")
        stats['n'].add((r['n'], r['uniq'])); stats['pos'].add(r['i'])
        if r['ok'] != [r['ans']]: stats['one'] = False
    R.check(stats['n'] == {(3, 3)} and stats['one'], '雷達 30 局：每次 3 個不同候選點，只有 1 個是正確答案')
    R.check(stats['pos'] == {0, 1, 2}, '正確答案的順序是打亂的：%s' % stats['pos'])
    pg.wait_for_timeout(300)
    R.check(pg.evaluate(VIS) == [0, 1, 2], '提示前三個點都顯示')
    up = J(pg, """const t=J.targets.find(x=>x.m===J.curAns),P=t.obj.position,D=J.D,up=P.y>30;
      for(let k=0;k<16;k++){const g=k*Math.PI/8,x=P.x+Math.cos(g)*60,z=P.z+Math.sin(g)*60;if(J.wallDist(x,z)<12)continue;
        D.x=x;D.z=z;D.y=up?P.y-20:P.y+20;D.vf=D.vs=D.vy=0;D.yaw=Math.atan2(P.x-x,P.z-z)+Math.PI;break}return up""")
    pg.wait_for_timeout(400)
    i = J(pg, "return J.picks.findIndex(t=>t.m===J.curAns)")
    tr = pg.evaluate("i=>document.querySelectorAll('#rdDots g')[i].getAttribute('transform')", i); x, y = [float(v) for v in re.findall(r'-?[\d.]+', tr)]
    arrow = pg.evaluate("i=>document.querySelectorAll('#rdDots g')[i].querySelector('text').textContent", i)
    R.check(abs(x) < 2 and y < -10, '正對目標：紅點在雷達正上方 (%.1f, %.1f)' % (x, y))
    R.check(arrow == ('▲' if up else '▼'), '目標比較%s：顯示 %s（%s）' % ('高' if up else '低', '▲' if up else '▼', arrow))
    J(pg, "J.D.yaw+=Math.PI/2"); pg.wait_for_timeout(300)
    tr = pg.evaluate("i=>document.querySelectorAll('#rdDots g')[i].getAttribute('transform')", i); x, y = [float(v) for v in re.findall(r'-?[\d.]+', tr)]
    R.check(x > 10 and abs(y) < 2, '機頭向左轉 90°：紅點跑到右邊 (%.1f, %.1f)' % (x, y))
    J(pg, "J.D.yaw=Math.PI/2"); pg.wait_for_timeout(300)
    nx = float(pg.get_attribute('#rdN', 'x'))
    R.check(nx > 35, '面向西邊：N 在右邊 (x=%.0f)' % nx)
    b.close()
    for w, h in ((844, 390), (900, 480), (667, 375), (1440, 800)):
        b, pg, errs = page(p, width=w, height=h)
        pg.check('#optPy'); start(pg, 'shoot'); pg.wait_for_timeout(300)
        box = {k: pg.locator(q).bounding_box() for k, q in (('雷達', '#radar'), ('速度', '#spdBox'), ('右搖桿', '#rs'), ('搖桿字', '#rs .l'), ('射擊', '#fire'), ('題目', '#prompt'), ('選單', '#menuBtn'), ('分數', '#hpW'))}
        hit = lambda a, c: a['x'] < c['x'] + c['width'] and c['x'] < a['x'] + a['width'] and a['y'] < c['y'] + c['height'] and c['y'] < a['y'] + a['height']
        box['分數']['width'] += 11 * pg.evaluate("document.getElementById('hpW').getBoundingClientRect().width / document.getElementById('hpW').offsetWidth")   # 外框比血條寬一點
        pairs = [(a, c) for a, c in (('雷達', '速度'), ('雷達', '右搖桿'), ('雷達', '搖桿字'), ('雷達', '射擊'), ('雷達', '題目'), ('速度', '選單'), ('分數', '題目')) if hit(box[a], box[c])]
        R.check(not pairs and box['雷達']['x'] + box['雷達']['width'] <= w and not pg.is_visible('#hdBox'), f'{w}×{h} 版面不重疊 {pairs}')
        b.close()

    # ───── 11) 高射炮 ─────
    b, pg, errs = page(p)
    start(pg, 'shoot')
    r = J(pg, """const bad=[];let minT=99;for(let k=0;k<60;k++){J.buildArena();const g=J.guns;
      if(g.length!==6||g.filter(x=>x.kind==='tone').length!==3)bad.push('數量'+g.length);
      if(g.some(x=>Math.hypot(x.x,x.z-6)<110))bad.push('太靠近出生點');
      if(g.some(x=>J.groundH(x.x,x.z)<-0.2))bad.push('在河裡');
      if(g.some(x=>J.wallDist(x.x,x.z)<22))bad.push('卡岩壁');
      for(const t of J.targets)for(const x of g){const d=Math.hypot(t.obj.position.x-x.x,t.obj.position.z-x.z);if(d<(t.gnd?30:18))bad.push('量詞疊到砲')}
      minT=Math.min(minT,J.targets.length)}
      let cov=0,N=0;for(let k=0;k<4000;k++){const a=Math.random()*6.283,r=Math.sqrt(Math.random())*260;const x=Math.cos(a)*r,z=Math.sin(a)*r;N++;if(J.guns.some(g=>Math.hypot(g.x-x,g.z-z)<=J.AA_RANGE))cov++}
      return {bad:[...new Set(bad)],minT,cov:cov/N}""")
    R.check(not r['bad'], '重蓋場地 60 次：聲調砲、大喇叭各 3 座，位置都合理 %s' % r['bad'])
    R.check(r['minT'] == 30, '加了高射炮後場上仍有 30 個量詞（最少 %d）' % r['minT'])
    print('       射程涵蓋場地約 %d%%' % round(r['cov']*100))
    pg.click('#menuBtn'); R.check(J(pg, "return [J.guns.length,J.shells.length,J.warn]") == [0, 0, None], '回選單：高射炮和砲彈清掉')
    pg.click('#go'); pg.wait_for_timeout(400)
    NEAR = """const D=J.D;for(const g of J.guns)for(let k=0;k<16;k++){const a=k*Math.PI/8,x=g.x+Math.cos(a)*45,z=g.z+Math.sin(a)*45;
      if(J.lineBlocked(g.x,g.z,x,z)||J.wallDist(x,z)<12||J.guns.some(o=>o!==g&&Math.hypot(o.x-x,o.z-z)<=J.AA_RANGE))continue;
      D.x=x;D.z=z;D.y=40;D.yaw=Math.atan2(g.x-x,g.z-z)+Math.PI;D.vf=D.vs=D.vy=0;return J.guns.indexOf(g)}return -1"""
    gi = J(pg, NEAR); R.check(gi >= 0, '停在一座砲 45 公尺外'); pg.wait_for_timeout(200)
    ry = J(pg, "const g=J.guns[a];return [g.obj.rotation.y,Math.atan2(J.D.x-g.x,J.D.z-g.z)]", gi)
    R.check(abs(ry[0] - ry[1]) < 0.01, '砲口轉向無人機')
    J(pg, "J.setQT(0);J.setAALast(-99);window.__noAA=false")
    pg.wait_for_function("window.__dron.qT>2.5", timeout=30000); R.check(J(pg, "return J.warn===null&&J.shells.length===0&&J.aaLast===-99"), '每題開頭 3 秒不開火')
    pg.wait_for_function("window.__dron.warn!==null", timeout=30000); q0 = J(pg, "return J.qT")
    R.check(q0 >= 3 and 'warn' in pg.get_attribute('#danger', 'class') and J(pg, "return J.warn.gun===J.guns[a]", gi), '3 秒後最近的砲預警：畫面紅光（qT=%.1f）' % q0)
    t0 = J(pg, "return J.playT"); pg.wait_for_function("window.__dron.shells.length>0", timeout=30000, polling=20); t1 = J(pg, "return J.playT")
    R.check(0.8 < t1 - t0 < 1.5, '預警約 1 秒後開火（%.2f 秒）' % (t1 - t0))
    f1 = J(pg, "return J.aaLast"); J(pg, "J.setHP(100);J.setQT(5)")
    pg.wait_for_function("f=>window.__dron.aaLast>f", arg=f1, timeout=60000, polling=20); f2 = J(pg, "return J.aaLast")
    R.check(5.8 < f2 - f1 < 6.6, '兩發相隔約 6 秒（%.2f）' % (f2 - f1))
    J(pg, "window.__noAA=true"); pg.wait_for_timeout(2500)
    FORCE = "J.setHP(a[1]);const r=Math.random;Math.random=()=>a[0];J.fireGun(J.guns[%d]);Math.random=r" % gi
    J(pg, FORCE, [0.0, 100]); pg.wait_for_function("window.__dron.shells.length===0", timeout=15000)
    R.check(J(pg, "return J.hp") == 90 and pg.inner_text('#hpN') == '90', '被打中：血 −10')
    R.check(not (pg.get_attribute('#fb', 'class') or '').count('show'), '被打中不顯示原因文字')
    J(pg, FORCE, [0.99, 90]); pg.wait_for_function("window.__dron.shells.length===0", timeout=15000)
    R.check(J(pg, "return J.hp") == 90, '沒打中：不扣血')
    # 機率與「不動」
    for st, want in ((3.0, 0.6), (1.9, 0.2), (0.0, 0.2)):
        rate = J(pg, "J.setStill(a);let h=0,N=1500;for(let i=0;i<N;i++){J.fireGun(J.guns[0]);h+=J.shells[J.shells.length-1].hit?1:0;const b=J.shells.pop();b.m.parent.remove(b.m)}return h/N", st)
        R.check(abs(rate - want) < 0.045, '停了 %.1f 秒：命中率 %.2f（設定 %.1f）' % (st, rate, want))
    J(pg, "const D=J.D;D.vf=D.vs=D.vy=0"); s0 = J(pg, "J.setStill(0);return J.playT"); pg.wait_for_function("window.__dron.playT>%f" % (s0 + 2.3), timeout=30000)
    R.check(J(pg, "return J.stillT") >= 2, '停住超過 2 秒：算不動')
    J(pg, "J.D.y=45"); hold(pg, 'ArrowUp', 0.8); pg.keyboard.down('ArrowDown'); pg.wait_for_function("window.__dron.D.vy<-4", timeout=15000)   # 等它真的往下動起來（升轉降中間速度會接近 0）
    R.check(J(pg, "return J.stillT") == 0, '移動中：不動時間歸零'); pg.keyboard.up('ArrowDown')
    s0 = J(pg, "return J.playT"); pg.wait_for_function("window.__dron.playT>%f" % (s0 + 1.5), timeout=30000); y0 = J(pg, "return J.D.yaw"); hold(pg, 'ArrowLeft', 1.2)
    R.check(J(pg, "return J.stillT") >= 2, '只原地轉向：仍算不動')
    # 射程外、被岩壁擋住
    far = J(pg, """for(let k=0;k<20000;k++){const x=(Math.random()-.5)*600,z=(Math.random()-.5)*600;if(J.wallDist(x,z)>12&&J.guns.every(g=>Math.hypot(g.x-x,g.z-z)>95)&&J.guns.some(g=>Math.hypot(g.x-x,g.z-z)<150&&!J.lineBlocked(g.x,g.z,x,z))){J.D.x=x;J.D.z=z;J.D.y=40;J.D.vf=J.D.vs=J.D.vy=0;return true}}return false""")
    J(pg, "J.setQT(5);J.setAALast(-99);window.__noAA=false"); pg.wait_for_timeout(1500)
    R.check(far and J(pg, "return J.warn===null&&J.shells.length===0"), '射程 90 公尺外：不開火')
    J(pg, "window.__noAA=true")
    blk = J(pg, """for(let n=0;n<40;n++){for(const g of J.guns)for(let k=0;k<400;k++){const a=Math.random()*6.283,r=20+Math.random()*68,x=g.x+Math.cos(a)*r,z=g.z+Math.sin(a)*r;
      if(J.wallDist(x,z)>10&&J.lineBlocked(g.x,g.z,x,z)&&J.guns.every(o=>Math.hypot(o.x-x,o.z-z)>90||J.lineBlocked(o.x,o.z,x,z))){J.D.x=x;J.D.z=z;J.D.y=40;J.D.vf=J.D.vs=J.D.vy=0;return true}}J.buildArena()}return false""")
    J(pg, "J.setQT(5);J.setAALast(-99);window.__noAA=false"); pg.wait_for_timeout(1500)
    R.check(blk and J(pg, "return J.warn===null&&J.shells.length===0"), '躲在岩壁後面：不開火')
    J(pg, "window.__noAA=true")
    gi = J(pg, NEAR); pg.set_viewport_size({'width': 480, 'height': 900}); pg.wait_for_timeout(500)
    J(pg, "J.setQT(5);J.setAALast(-99);window.__noAA=false"); pg.wait_for_timeout(1500)
    R.check(pg.is_visible('#rotate') and J(pg, "return J.warn===null&&J.shells.length===0"), '手機直拿（顯示請橫放）：不開火')
    pg.set_viewport_size({'width': 900, 'height': 480}); pg.wait_for_function("window.__dron.warn!==null", timeout=15000)
    R.check(True, '轉回橫向：恢復開火')
    J(pg, "window.__noAA=true"); R.check(not errs, '沒有網頁錯誤 %s' % errs)
    b.close()
    # 答題回饋停火、答對回血、血量歸零
    b, pg, errs = page(p)
    start(pg, 'shoot'); J(pg, "J.setHP(70)")
    aim_at(pg, J(pg, "return J.curAns")); pg.wait_for_timeout(150); fire(pg)
    R.check(J(pg, "return J.hp") == 80, '答對回血 +10（70→80）')
    pg.wait_for_function("window.__dron.round===2&&window.__dron.state==='play'", timeout=15000)
    gi = J(pg, NEAR); J(pg, "J.setQT(3.1);J.setAALast(-99);window.__noAA=false"); pg.wait_for_function("window.__dron.warn!==null", timeout=15000)
    wrong = J(pg, "return J.targets.find(x=>!x.dead&&!J.target.a.includes(x.m)).m")
    aim_at(pg, wrong); pg.wait_for_timeout(150)
    J(pg, "const r=Math.random;Math.random=()=>0.99;J.fireGun(J.guns[0]);Math.random=r"); fire(pg)
    R.check(J(pg, "return [J.state,J.warn,J.shells.length]") == ['fb', None, 0] and 'warn' not in (pg.get_attribute('#danger', 'class') or ''), '答題回饋：預警取消、飛行中的砲彈消失')
    pg.wait_for_timeout(1200)
    R.check(J(pg, "return [J.hp,J.shells.length]") == [60, 0], '回饋期間停火，只扣射錯的 20（80→60）')
    J(pg, "window.__noAA=true"); pg.wait_for_function("window.__dron.state==='play'", timeout=15000)
    J(pg, "J.setHP(10);const r=Math.random;Math.random=()=>0;J.fireGun(J.guns[0]);Math.random=r")
    pg.wait_for_function("window.__dron.hp===0", timeout=15000)
    R.check('血量歸零' in pg.inner_text('#fb') and pg.inner_text('#hpN') == '0', '血量歸零提示')
    wait_state(pg, 'end', 15000)
    R.check(pg.inner_text('#endT') == '任務失敗' and J(pg, "return [J.guns.length,J.shells.length]") == [0, 0], '被打到沒血：任務失敗')
    pg.click('#again'); pg.wait_for_timeout(400)
    R.check(J(pg, "return [J.hp,J.guns.length,J.shells.length]") == [100, 6, 0], '再玩一次：血量 100、6 座砲')
    b.close()
    # 飛過門不受影響
    b, pg, errs = page(p, extra="window.__noAA=false;")
    start(pg, 'shoot'); pg.click('#menuBtn'); start(pg, 'gate'); pg.wait_for_timeout(4000)
    R.check(J(pg, "return [J.guns.length,J.shells.length,J.warn,J.lives]")[:3] == [0, 0, None], '飛過門：沒有高射炮')
    R.check(not pg.is_visible('#radar') and not pg.is_visible('#hpW') and pg.is_visible('#lf') and pg.is_visible('#hdBox') and pg.evaluate("document.getElementById('spdBox').style.top") == '150px', '飛過門：沒有雷達與血條，畫面維持原狀')
    R.check(not errs, '沒有網頁錯誤 %s' % errs)
    b.close()

    # ───── 12) 背景音樂 ─────
    b, pg, errs = page(p)
    BG = "return {on:!!J.bgm.bus,st:J.bgm.style,bar:J.bgm.bar,played:J.bgm.played,next:J.bgm.next,vol:J.bgm.bus?J.bgm.bus.gain.value:null,ctx:J.actx?J.actx.state:null,t:J.actx?J.actx.currentTime:0}"
    def vol_near(v, t=8000):
        pg.wait_for_function("v=>window.__dron.bgm.bus&&Math.abs(window.__dron.bgm.bus.gain.value-v)<0.012", arg=v, timeout=t)
        return True
    R.check(pg.is_checked('#optMusic') and J(pg, BG)['on'] is False, '選單預設開音樂；在選單時不播')
    start(pg, 'shoot'); a = J(pg, BG)
    R.check(a['on'] and a['ctx'] == 'running' and a['st'] == 'A', '射擊玩法：開始就播配樂 A %s' % a)
    J(pg, "const an=J.actx.createAnalyser();an.fftSize=2048;J.bgm.bus.connect(an);window.__an=an")
    pk = 0
    for k in range(15):
        pg.wait_for_timeout(120)
        pk = max(pk, pg.evaluate("()=>{const d=new Float32Array(2048);window.__an.getFloatTimeDomainData(d);return Math.max(...d.map(Math.abs))}"))
    R.check(0.02 < pk < 0.5, '真的有聲音、音量在合理範圍（峰值 %.2f）' % pk)
    a = J(pg, BG); pg.wait_for_timeout(5000); c = J(pg, BG)
    R.check(c['bar'] > a['bar'] and c['next'] > c['t'] and abs((c['played'] - a['played']) - (c['t'] - a['t'])) < 2.5, '持續往下播，播放秒數和實際時間一致（%.1f / %.1f）' % (c['played'] - a['played'], c['t'] - a['t']))
    # 大約 1 分鐘換段、等 8 小節樂句結束才換（不用真的等：停掉自動排程，一小節一小節自己排，只記錄排了什麼）
    seq = J(pg, """const B=J.bgm,kit=B.kit,out=[];clearInterval(B.timer);B.kit=(st,b)=>out.push([st,b]);B.style='A';B.bar=0;B.played=0;
      for(let i=0;i<112;i++){B.next=J.actx.currentTime+0.2;J.bgmTick();}
      B.kit=kit;return out""")
    runs = []
    for st, b_ in seq:
        if not runs or runs[-1][0] != st: runs.append([st, 0, b_])
        runs[-1][1] += 1
    R.check(runs[:3] == [['A', 32, 0], ['B', 40, 0], ['A', 32, 0]] and runs[3][0] == 'B', '約 1 分鐘換段，換段時從頭播：%s' % runs)
    secs = [n * 240 / (126 if st == 'A' else 150) for st, n, _ in runs[:3]]
    R.check(all(60 <= t < 66 for t in secs), '每段實際長度 60～65 秒：%s' % [round(t, 1) for t in secs])
    J(pg, "J.bgm.style='A';J.bgm.played=59.9;J.bgmStart()"); pg.wait_for_timeout(2500)
    R.check(J(pg, BG)['st'] == 'A', '滿 1 分鐘但樂句還沒結束：先不換')
    J(pg, "J.bgm.style='B';J.bgm.played=0;J.bgmStart()"); pg.wait_for_timeout(4000)
    kept = J(pg, BG)['played']; pg.click('#menuBtn'); a = J(pg, BG); pg.wait_for_timeout(2500); c = J(pg, BG)
    R.check(not a['on'] and c['next'] == a['next'] and c['played'] == a['played'] >= kept, '回選單：音樂停止、不再排音符、計時暫停')
    start(pg, 'gate'); c = J(pg, BG)
    R.check(c['on'] and c['st'] == 'B' and c['played'] >= kept, '飛過門也有配樂；時間接著累計（%.1f → %.1f）' % (kept, c['played']))
    pg.wait_for_timeout(3500); vol_near(0.2)
    pg.click('#spk'); low = vol_near(0.05)
    R.check(low, '念中文時音樂變小聲')
    R.check(vol_near(0.2), '念完恢復音量（手機沒回報念完也會恢復）')
    J(pg, "window.__u=[];const o=speechSynthesis.speak;speechSynthesis.speak=u=>{window.__u.push(u);o(u)}")
    J(pg, "J.say('一二三四五六七八九十一二三四五六七八九十')"); vol_near(0.05); J(pg, "window.__u[0].onend()"); R.check(vol_near(0.2, 3000), '一回報念完就恢復音量')
    pg.evaluate("()=>{Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});document.dispatchEvent(new Event('visibilitychange'))}")
    R.check(J(pg, BG)['on'] is False, '切到別的 App：音樂停止')
    pg.evaluate("()=>{Object.defineProperty(document,'hidden',{configurable:true,get:()=>false});document.dispatchEvent(new Event('visibilitychange'))}")
    R.check(J(pg, BG)['on'] is True, '切回遊戲：音樂恢復')
    J(pg, "J.endGame(false)"); R.check(J(pg, BG)['on'] is False and pg.is_visible('#end'), '遊戲結束：音樂停止')
    pg.evaluate("()=>document.dispatchEvent(new Event('visibilitychange'))")
    R.check(J(pg, BG)['on'] is False, '結算畫面切回來：不播')
    pg.click('#again'); pg.wait_for_timeout(300); R.check(J(pg, BG)['on'] is True, '再玩一次：音樂又開始')
    # 結束畫面配樂
    JG = "return {on:!!J.jingle.bus,win:J.jingle.win,len:J.jingle.len}"
    R.check(J(pg, JG)['on'] is False, '再玩一次：結束配樂停掉')
    def peak_of_jingle():
        J(pg, "const an=J.actx.createAnalyser();an.fftSize=2048;J.jingle.bus.connect(an);window.__jn=an")
        m = 0
        for k in range(12):
            pg.wait_for_timeout(150)
            m = max(m, pg.evaluate("()=>{const d=new Float32Array(2048);window.__jn.getFloatTimeDomainData(d);return Math.max(...d.map(Math.abs))}"))
        return m
    played = []
    for win, name, title in ((True, '勝利', '任務完成'), (False, '戰敗', '任務失敗')):
        J(pg, "J.endGame(a)", win); g = J(pg, JG); played.append(g['len'])
        R.check(g['on'] and g['win'] is win and 4 < g['len'] < 8 and J(pg, BG)['on'] is False and title in pg.inner_text('#endT'), f'{name}結算畫面：停掉背景音樂、播{name}配樂 {g}')
        pk = peak_of_jingle(); R.check(0.03 < pk < 0.6, f'{name}配樂真的有聲音（峰值 {pk:.2f}）')
        pg.wait_for_function("!window.__dron.jingle.bus", timeout=15000)
        R.check(pg.is_visible('#end') and J(pg, BG)['on'] is False, f'{name}配樂播一次就結束，之後安靜')
        pg.click('#again'); pg.wait_for_timeout(300)
    off = J(pg, """const run=async w=>{const sr=22050,oc=new OfflineAudioContext(1,8*sr,sr),len=J.endJingle(oc,oc.destination,w,0.05),x=(await oc.startRendering()).getChannelData(0);
        const pk=(a,b)=>{let m=0;for(let i=Math.floor(a*sr);i<Math.min(x.length,b*sr);i++)m=Math.max(m,Math.abs(x[i]));return m};
        return {len,all:pk(0,len),tail:pk(len+0.2,8),sum:Array.from(x.slice(sr,sr*2)).reduce((s,v)=>s+Math.abs(v),0)}};
      return Promise.all([run(true),run(false)])""")
    R.check(all(o['all'] > 0.1 and o['tail'] < 0.01 for o in off) and abs(off[0]['sum'] - off[1]['sum']) > 1, '勝利與戰敗是兩段不同的音樂，時間到就沒聲音 %s' % [(round(o['len'], 1), round(o['all'], 2), round(o['tail'], 4)) for o in off])
    R.check(all(abs(n - o['len']) < 0.01 for n, o in zip(played, off)) and abs(played[0] - played[1]) > 0.3, '結算畫面實際播的就是各自那一段（%.2f／%.2f 秒）' % tuple(played))
    J(pg, "J.endGame(true)"); pg.click('#toMenu'); R.check(J(pg, JG)['on'] is False and pg.is_visible('#menu'), '結算畫面按回選單：結束配樂停止')
    start(pg, 'gate'); J(pg, "J.endGame(false)"); g = J(pg, JG); R.check(g['on'] and g['win'] is False, '飛過門也有結束配樂')
    pg.evaluate("()=>{Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});document.dispatchEvent(new Event('visibilitychange'))}")
    R.check(J(pg, JG)['on'] is False, '結算畫面切到別的 App：結束配樂停止')
    pg.evaluate("()=>{Object.defineProperty(document,'hidden',{configurable:true,get:()=>false});document.dispatchEvent(new Event('visibilitychange'))}")
    R.check(J(pg, JG)['on'] is False and J(pg, BG)['on'] is False, '切回結算畫面：不重播')
    pg.click('#again'); pg.wait_for_timeout(300)
    pg.click('#menuBtn'); pg.uncheck('#optMusic'); start(pg, 'shoot')
    pg.evaluate("()=>document.dispatchEvent(new Event('visibilitychange'))")
    R.check(J(pg, BG)['on'] is False, '取消勾選：不播音樂')
    J(pg, "J.endGame(true)"); R.check(J(pg, "return J.jingle.bus===null") and pg.is_visible('#end'), '取消勾選：結束畫面也不播')
    pg.click('#again'); pg.wait_for_timeout(300)
    J(pg, "J.say('一二三')"); R.check(J(pg, BG)['on'] is False and not errs, '關音樂時念中文正常、沒有網頁錯誤 %s' % errs)
    pg.click('#menuBtn'); pg.check('#optMusic'); pg.check('#optListen'); start(pg, 'shoot')
    R.check(vol_near(0.05) and vol_near(0.2, 12000), '聽力模式：開局念題目時小聲，之後恢復')
    b.close()

# ───── 13) 題目拼音、作答後填字 ─────
with sync_playwright() as p:
    import unicodedata
    b, pg, errs = page(p, width=667, height=375)
    rows = J(pg, "return [...J.MBANK.map(i=>[i.n,i.py]),...Object.values(J.SETS).flatMap(s=>s.w.map(w=>[w.zh,w.py]))].map(([z,y])=>[z,y,J.wordParts(z,y)])")
    bad = [r for r in rows if len(r[2]) != len(r[0]) or ''.join(x[1] for x in r[2]) != r[0] or ''.join(x[0] for x in r[2]) != r[1].replace(' ', '') or not all(x[0] for x in r[2])]
    R.check(len(rows) == 140 and not bad, '題庫 140 個詞的拼音都能一字一段：%d 個切不開 %s' % (len(bad), bad[:4]))
    want = {'蛋糕': 'dàn gāo', '黃瓜': 'huáng gua', '珍珠奶茶': 'zhēn zhū nǎi chá', '腳踏車': 'jiǎo tà chē', '星星': 'xīng xing', '太陽': 'tài yáng', '衣服': 'yī fú', '牛奶': 'niú nǎi',
            '蘋果': 'píng guǒ', '公車': 'gōng chē', '計程車': 'jì chéng chē', '鑰匙': 'yào shi', '房間': 'fáng jiān', '新聞': 'xīn wén', '可樂': 'kě lè', '紅色': 'hóng sè'}
    got = {r[0]: ' '.join(x[0] for x in r[2]) for r in rows}
    R.check(all(got[k] == v for k, v in want.items()), '切的位置正確：%s' % {k: got[k] for k, v in want.items() if got[k] != v})
    ex = J(pg, "return [['反感','fǎngǎn'],['西安',\"xī'ān\"],['方案',\"fāng'àn\"],['女兒','nǚ ér']].map(([z,y])=>J.wordParts(z,y).map(x=>x[0]).join('|'))")
    R.check(ex == ['fǎn|gǎn', 'xī|ān', 'fāng|àn', 'nǚ|ér'], '以後新增詞：隔音符號、空格、ü 都切得對 %s' % ex)
    R.check(J(pg, "return J.wordParts('三個字','abc')") == [['abc', '三個字']], '拼音寫錯切不開：整個詞共用一段拼音，不出錯')
    start(pg, 'shoot')
    allq = J(pg, """const out=[];J.MBANK.forEach((it,i)=>it.a.forEach(m=>{J.setQ(i,m);
        const pz=document.getElementById('pz'),pr=document.getElementById('prompt').getBoundingClientRect(),cols=[...pz.querySelectorAll('.rb')];
        const rs=cols.map(c=>{const t=c.querySelector('.rt').getBoundingClientRect(),z=c.querySelector('.rc').getBoundingClientRect();return {t,z}});
        out.push({n:it.n,m,py:J.MPY[m],c:cols.map(c=>[c.querySelector('.rt').textContent,c.querySelector('.rc').textContent,c.className]),
          above:rs.every(r=>r.t.bottom<=r.z.top+1&&Math.abs((r.t.left+r.t.right)-(r.z.left+r.z.right))<3),
          inside:rs.every(r=>r.t.left>=pr.left&&r.t.right<=pr.right&&r.z.left>=pr.left&&r.z.right<=pr.right),
          oneRow:new Set(rs.map(r=>Math.round(r.t.top))).size===1, bottom:pr.bottom})}));return out""")
    def yi(m): return 'yí' if m == '個' or '\u0300' in unicodedata.normalize('NFD', J(pg, "return J.MPY[a]", m)) else 'yì'
    yimap = {m: yi(m) for m in {q['m'] for q in allq}}
    wrong = [(q['m'], q['c'][0][0]) for q in allq if q['c'][0][:2] != [yimap[q['m']], '一']]
    R.check(not wrong and yimap['個'] == 'yí' and yimap['場'] == 'yì' and yimap['隻'] == 'yì' and yimap['條'] == 'yì' and yimap['本'] == 'yì' and yimap['件'] == 'yí' and yimap['輛'] == 'yí', '「一」依量詞變調（一二三聲 yì、四聲和「個」yí）：%s' % wrong[:4])
    R.check(all(q['c'][1] == [q['py'], '', 'rb blank'] and chars(q['c'][2:]) == q['n'] for q in allq), '全部 %d 種題目：空格上面是該量詞拼音、字空著' % len(allq))
    R.check(all(q['above'] for q in allq), '拼音在字的正上方')
    R.check(all(q['inside'] and q['oneRow'] and q['bottom'] < 375 * 0.4 for q in allq), '窄螢幕 667×375：題目一行放得下、不超出框、不擋準星（框底最低 %d）' % max(q['bottom'] for q in allq))
    gw = J(pg, """J.cfg.mode='gate';const out=Object.values(J.SETS).flatMap(s=>s.w).map(w=>{J.setW(w);const pr=document.getElementById('prompt').getBoundingClientRect();
        return [...document.querySelectorAll('#pz .rb span')].every(e=>{const r=e.getBoundingClientRect();return r.left>=pr.left&&r.right<=pr.right})&&new Set([...document.querySelectorAll('#pz .rb')].map(e=>Math.round(e.getBoundingClientRect().top))).size===1});J.cfg.mode='shoot';return out""")
    R.check(len(gw) == 40 and all(gw), '飛過門 40 個詞的題目也放得下')
    d = J(pg, "return Object.fromEntries(['夢','電影','新聞'].map(n=>[n,J.MBANK.find(i=>i.n===n).a]))")
    R.check(d == {'夢': ['個', '場'], '電影': ['部', '場'], '新聞': ['則', '條']}, '夢、電影、新聞的可接受量詞：%s' % d)
    R.check(J(pg, "return J.MPY['個']") == 'ge', '量詞「個」標 ge')
    ok = {'老虎':'頭','手機':'部','門':'道','鑰匙':'支','裙子':'件','報紙':'張','腳踏車':'台','摩托車':'台','雲':'片'}
    got = J(pg, "return Object.fromEntries(J.MBANK.map(i=>[i.n,i]))")
    miss = [(n, m) for n, m in ok.items() if m not in got[n]['a'] or m in got[n]['x']]
    R.check(not miss, '清單甲類：九個名詞多一個算對的量詞 %s' % miss)
    R.check(got['眼鏡']['a'] == ['副'] and '支' not in got['眼鏡']['x'], '眼鏡只有「副」算對（「支」算錯）：%s' % got['眼鏡'])
    hide = {'蘋果':'個','醫院':'所/座/個','手錶':'塊/個','披薩':'個/份','麵包':'片/條','飯':'份','房子':'所','腳踏車':'部','手套':'隻','馬':'頭','手機':'個','門':'個','電視':'個/部','湖':'個/片/面','刀子':'支','鏡子':'個/塊/片','湯':'道/份','草':'片/把','雲':'塊','考試':'個'}
    miss = [(n, m) for n, v in hide.items() for m in v.split('/') if m not in got[n]['x']]
    R.check(not miss, '清單乙、丙類（抽查 %d 個名詞）：出題時場上不放 %s' % (len(hide), miss))
    both = [i['n'] for i in got.values() if set(i['a']) & set(i['x']) or len(set(i['a'])) != len(i['a']) or len(set(i['x'])) != len(i['x'])]
    R.check(not both, '題庫沒有重複或自相矛盾的量詞：%s' % both)
    nope = J(pg, """const bad=[];const items=J.MBANK.filter(i=>['老虎','手機','腳踏車','雲'].includes(i.n));
        for(let k=0;k<200;k++){const {qs,field}=J.pickArena();for(const q of qs){if(field.length<30)bad.push(['場上不足30',field.length]);
        const o=field.filter(m=>m!==q.ans&&(q.it.a.includes(m)||q.it.x.includes(m)));if(o.length)bad.push([q.it.n,o]);}}return bad.slice(0,5)""")
    R.check(not nope, '加清單後出題 200 次：場上 30 個量詞、沒有說得通的干擾項：%s' % nope)
    b.close()
    b, pg, errs = page(p)
    start(pg, 'shoot'); before = prompt_cols(pg); ans = J(pg, "return J.curAns")
    aim_at(pg, ans); pg.wait_for_timeout(150); fire(pg); c = prompt_cols(pg)
    R.check(c[1] == [before[1][0], ans, 'blank filled'] and c[0] == before[0] and c[2:] == before[2:], '射對：正確量詞填進空格，拼音不變 %s' % c)
    pg.wait_for_function("window.__dron.round===2&&window.__dron.state==='play'", timeout=15000); c = prompt_cols(pg)
    R.check(c[1][1:] == ['', 'blank'] and c[1][0] == J(pg, "return J.MPY[J.curAns]"), '下一題：空格清空、換新的量詞拼音 %s' % c)
    ans = J(pg, "return J.curAns"); wrong_m = J(pg, "return J.targets.find(x=>!x.dead&&!J.target.a.includes(x.m)).m")
    aim_at(pg, wrong_m); pg.wait_for_timeout(150); fire(pg); c = prompt_cols(pg)
    R.check(c[1][1:] == [ans, 'blank filled'], '射錯（射了「%s」）：空格填正確的「%s」' % (wrong_m, ans))
    R.check(not errs, '沒有網頁錯誤 %s' % errs)
    b.close()

print('FAILS', R.fails); sys.exit(1 if R.fails else 0)
