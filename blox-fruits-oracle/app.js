const T={en:{market:'Market',pick:'Pick an item',trade:'Check a trade',give:'You give',get:'You get',solve:'Build offer from my inventory',card:'Save trade card',inv:'My inventory',add:'Add',none:'No verified price yet',today:'Today',later:'14 days (untested model)',Win:'Win',Fair:'Fair',Loss:'Loss',Unknown:'Unknown',worth:'Net worth',nooffer:'No offer within 5%. Pick an item under You get and add more to your inventory.',conf:'Confidence',trades:'Trades 24h / 7d',out:'Outliers removed',rej:'Trades rejected site-wide',peg:'Fixed Robux peg',blocked:'Blocked by the 40% Beli rule',ok:'Passes the 40% Beli rule',unknown:'40% rule: check in game',fail:'Could not load market data. Run the Update market workflow, then reload.',save:'Could not save in this browser.'},
vi:{market:'Thị trường',pick:'Chọn vật phẩm',trade:'Kiểm tra giao dịch',give:'Bạn đưa',get:'Bạn nhận',solve:'Tạo đề nghị từ kho của tôi',card:'Lưu thẻ giao dịch',inv:'Kho của tôi',add:'Thêm',none:'Chưa có giá đã xác minh',today:'Hôm nay',later:'14 ngày (mô hình chưa kiểm chứng)',Win:'Lời',Fair:'Ngang',Loss:'Lỗ',Unknown:'Chưa rõ',worth:'Tổng tài sản',nooffer:'Không có đề nghị chênh dưới 5%. Chọn vật phẩm ở ô Bạn nhận và thêm đồ vào kho.',conf:'Độ tin cậy',trades:'Giao dịch 24h / 7 ngày',out:'Giá ngoại lệ đã loại',rej:'Giao dịch bị loại (toàn trang)',peg:'Neo theo Robux',blocked:'Bị chặn bởi luật 40% Beli',ok:'Đạt luật 40% Beli',unknown:'Luật 40%: kiểm tra trong game',fail:'Không tải được dữ liệu. Hãy chạy workflow Update market rồi tải lại.',save:'Trình duyệt không lưu được.'}};
const $=s=>document.querySelector(s),esc=s=>String(s).replace(/[&<>"]/g,c=>`&#${c.charCodeAt(0)};`);
const load=(k,d)=>{try{return JSON.parse(localStorage.getItem(k))??d}catch{return d}};
const store=(k,v)=>{try{localStorage.setItem(k,JSON.stringify(v))}catch{alert(t('save'))}};
let lang=load('lang','en'),inv=load('inv',{}),snaps=load('snaps',{}),items={},M={items:{},audit:{}},hist=[],events=[],chart,current;
const t=k=>T[lang][k],fmt=v=>v==null?'–':Math.round(v).toLocaleString(lang),row=i=>M.items[i]||{};
// GitHub Pages does not rebuild on the workflow's commits, so read data from the repo itself.
const base=location.hostname.endsWith('.github.io')&&location.pathname.length>1?`https://raw.githubusercontent.com/${location.hostname.split('.')[0]}/${location.pathname.split('/')[1]}/main/`:'';
const file=async n=>{const r=await fetch(`${base}data/${n}?t=${Date.now()}`);if(!r.ok)throw Error(n);return r.text()};

const bundle=id=>{const o={};document.querySelectorAll(`#${id} select`).forEach(s=>s.value&&(o[s.value]=(o[s.value]||0)+1));return o};
function total(b,later){let s=0;for(const[i,q]of Object.entries(b)){let v=row(i).fair;if(v==null)return null;if(later){const c=row(i).forecast?.change_14d_pct;if(c==null)return null;v*=1+c/100}s+=v*q}return s||null}
function verdict(a,b,later){const x=total(a,later),y=total(b,later);if(!x||!y)return{v:'Unknown',p:null};const p=100*(y/x-1);return{v:p>5?'Win':p<-5?'Loss':'Fair',p}}
function beli(a,b){const all=[...Object.keys(a),...Object.keys(b)].map(i=>items[i]);if(all.some(x=>x.beli==null))return'unknown';
const sum=o=>Object.entries(o).reduce((s,[i,q])=>s+items[i].beli*q,0),x=sum(a),y=sum(b);
return Math.abs(x-y)/Math.max(x,y)<=(all.some(i=>i.kind!=='physical')?1:.4)+1e-9?'ok':'blocked'}
const line=(k,r)=>`<span class="${r.v}">${t(k)}: ${t(r.v)}${r.p==null?'':` (${r.p>0?'+':''}${r.p.toFixed(1)}%)`}</span>`;
function judge(){const a=bundle('give'),b=bundle('get');$('#verdict').innerHTML=Object.keys(a).length&&Object.keys(b).length?`${line('today',verdict(a,b))}<br>${line('later',verdict(a,b,true))}<br>${t(beli(a,b))}`:''}

function solve(){const target=Object.keys(bundle('get'))[0],goal=row(target).fair,pool=Object.keys(inv).filter(i=>row(i).fair&&i!==target),found=[];
(function walk(start,o,n,sum){if(n&&goal){const d=sum/goal-1;if(Math.abs(d)<=.05&&beli(o,{[target]:1})!=='blocked')found.push({o:{...o},d})}
if(n<4)for(let k=start;k<pool.length;k++){const i=pool[k];if((o[i]||0)<inv[i]){o[i]=(o[i]||0)+1;walk(k,o,n+1,sum+row(i).fair);if(!--o[i])delete o[i]}}})(0,{},0,0);
found.sort((x,y)=>Math.abs(x.d)-Math.abs(y.d));
$('#offers').innerHTML=found.slice(0,3).map(f=>`<p>${label(f.o)} (${(100*f.d).toFixed(1)}%)</p>`).join('')||`<p>${t('nooffer')}</p>`}
const label=o=>Object.entries(o).map(([i,q])=>`${q}× ${esc(items[i].name)}`).join(', ');

function list(){const q=$('#q').value.toLowerCase();$('#list').innerHTML=Object.entries(items).filter(([,x])=>x.name.toLowerCase().includes(q)).sort(([a],[b])=>(row(b).fair||0)-(row(a).fair||0)).map(([i,x])=>`<tr data-i="${i}" tabindex="0"><td>${esc(x.name)}${row(i).flags?.length?' ⚠️':''}</td><td>${fmt(row(i).fair)}</td></tr>`).join('')}
function show(i){current=i;const r=row(i),el=$('#chart');$('#name').textContent=items[i].name;delete $('#name').dataset.t;
chart?.remove();chart=null;el.innerHTML='';const h=hist.filter(x=>x.item===i);
if(h.length&&window.LightweightCharts){chart=LightweightCharts.createChart(el,{height:260,autoSize:true,layout:{background:{color:'#162640'},textColor:'#e8eef7'},grid:{vertLines:{visible:false},horzLines:{color:'#2a3f61'}}});
const c=chart.addCandlestickSeries();c.setData(h.map(x=>({time:x.date,open:+x.open,high:+x.high,low:+x.low,close:+x.close})));
for(const[k,color]of[['bid','#4cc38a'],['ask','#ef6a6a']])chart.addLineSeries({color,title:k}).setData(h.filter(x=>x[k]).map(x=>({time:x.date,value:+x[k]})));
c.setMarkers(events.filter(e=>e.items?.includes(i)&&e.date>=h[0].date&&e.date<=h.at(-1).date).sort((a,b)=>a.date.localeCompare(b.date)).map(e=>({time:e.date,position:'aboveBar',shape:'arrowDown',color:'#f2c14e',text:e.type})));chart.timeScale().fitContent()}
$('#audit').innerHTML=(r.fair==null?`<p>${t('none')}</p>`:`<p><b>${fmt(r.fair)} REU</b> · Bid ${fmt(r.bid)} · Ask ${fmt(r.ask)}</p>`)+
`<p>${r.source==='robux_peg'?t('peg'):`${t('conf')}: ${r.confidence??0}%`}<br>${t('trades')}: ${r.trades_24h??0} / ${r.trades_7d??0}<br>${t('out')}: ${r.outliers??0}<br>${t('rej')}: ${Object.values(M.audit.rejected||{}).reduce((a,b)=>a+b,0)}</p>`+(r.flags||[]).map(f=>`<p class="Fair">${esc(f.text)}</p>`).join('')}

function holdings(){$('#inv').innerHTML=Object.entries(inv).map(([i,q])=>`<li>${q}× ${esc(items[i]?.name||i)}<button data-rm="${esc(i)}" aria-label="Remove">−</button></li>`).join('');
const priced=Object.entries(inv).filter(([i])=>row(i).fair!=null),worth=priced.reduce((s,[i,q])=>s+row(i).fair*q,0),day=new Date().toISOString().slice(0,10);
const prev=Object.keys(snaps).filter(d=>d<day).sort().at(-1);if(worth){snaps[day]=worth;store('snaps',snaps)}
$('#worth').textContent=`${t('worth')}: ${fmt(worth)} REU`+(prev&&worth?` (${worth>=snaps[prev]?'+':''}${fmt(worth-snaps[prev])} / ${prev})`:'')+(priced.length<Object.keys(inv).length?` · ${t('none')}: ${Object.keys(inv).length-priced.length}`:'')}

function card(){const a=bundle('give'),b=bundle('get'),c=document.createElement('canvas'),x=c.getContext('2d');c.width=900;c.height=420;x.fillStyle='#0f1b2d';x.fillRect(0,0,900,420);
const text=(s,px,y,color='#e8eef7',size=26)=>{x.fillStyle=color;x.font=`${size}px Barlow,sans-serif`;x.fillText(s,px,y,400)};
text('Blox Fruits Oracle',30,50,'#f2c14e',34);[[a,'give',30],[b,'get',470]].forEach(([o,k,px])=>{text(t(k),px,110,'#9bb0cc');Object.entries(o).forEach(([i,q],n)=>text(`${q}× ${items[i].name}: ${fmt(row(i).fair)}`,px,155+n*40))});
const v=verdict(a,b);text(`${t('today')}: ${t(v.v)}${v.p==null?'':` ${v.p.toFixed(1)}%`}`,30,350,'#f2c14e',32);text((M.generated_at||'').slice(0,10),30,395,'#9bb0cc',20);
const l=document.createElement('a');l.download='trade.png';l.href=c.toDataURL();l.click()}

function render(){document.documentElement.lang=lang;document.querySelectorAll('[data-t]').forEach(e=>e.textContent=t(e.dataset.t));$('#lang').textContent=lang==='en'?'Tiếng Việt':'English';
const opts=Object.entries(items).map(([i,x])=>`<option value="${i}">${esc(x.name)}</option>`).join('');
for(const id of['give','get']){const old=[...document.querySelectorAll(`#${id} select`)].map(s=>s.value);$('#'+id).innerHTML=`<legend>${t(id)}</legend>`+[0,1,2,3].map(n=>`<select aria-label="${t(id)} ${n+1}"><option value="">–</option>${opts}</select>`).join('');document.querySelectorAll(`#${id} select`).forEach((s,n)=>s.value=old[n]||'')}
$('#add').innerHTML=opts;$('#offers').innerHTML='';list();holdings();judge();if(current)show(current)}

$('#q').oninput=list;$('#solve').onclick=solve;$('#card').onclick=card;$('.sides').onchange=judge;
$('#lang').onclick=()=>{lang=lang==='en'?'vi':'en';store('lang',lang);render()};
$('#list').onclick=$('#list').onkeydown=e=>{if(e.type==='keydown'&&e.key!=='Enter')return;const r=e.target.closest('tr');if(r)show(r.dataset.i)};
$('#addBtn').onclick=()=>{const i=$('#add').value;if(i){inv[i]=(inv[i]||0)+1;store('inv',inv);holdings()}};
$('#inv').onclick=e=>{const i=e.target.dataset.rm;if(i){if(!--inv[i])delete inv[i];store('inv',inv);holdings()}};
document.body.classList.toggle('mini',new URLSearchParams(location.search).get('mode')==='mini');
(async()=>{try{const[a,b]=await Promise.all([file('items_master.json'),file('market_data.json')]);items=Object.fromEntries(JSON.parse(a).items.map(x=>[x.id,x]));M=JSON.parse(b);
const[h,...rows]=(await file('history.csv')).trim().split('\n').map(l=>l.split(','));hist=rows.map(r=>Object.fromEntries(h.map((k,n)=>[k,r[n]])));
events=JSON.parse(await file('signals.json').catch(()=>'{}')).events||[];$('#updated').textContent=new Date(M.generated_at).toLocaleString();render()}
catch(e){console.error(e);$('#updated').textContent=t('fail')}})();
