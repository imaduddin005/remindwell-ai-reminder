// The screens. This file asks the API for data and draws it. All text is escaped with esc().
const root = document.querySelector('#app');
const dialog = document.querySelector('#dialog');
const toast = document.querySelector('#toast');
const state = {me:null, auth:'login', offset:0, rowOffset:0, listOffset:0, route:'', current:null, filter:'', drawn:''};
let toastTimer, renderVersion = 0;
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const icons = {
  mark:'<path d="M3 6.5h18v12H3z"/><path d="m3 7 9 7 9-7"/><path d="m15 3 2 2 4-4"/>',
  overview:'<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  customers:'<circle cx="9" cy="8" r="3"/><path d="M3 20v-2a6 6 0 0 1 12 0v2zM16 5a3 3 0 0 1 0 6m2 3a5 5 0 0 1 3 5v1"/>',
  campaigns:'<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m4 7 8 6 8-6"/>',
  settings:'<path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>',
  activity:'<path d="M3 12h4l3-8 4 16 3-8h4"/>',
  plus:'<path d="M12 5v14M5 12h14"/>',
  file:'<path d="M6 3h8l5 5v13H6zM14 3v6h5M9 13h7M9 17h7"/>'
};
function icon(name){return '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">'+(icons[name]||'')+'</svg>'}
function brand(){return '<div class="brand"><span class="brand-mark">'+icon('mark')+'</span>Remindwell</div>'}
function notify(message, error=false){
  toast.textContent=message; toast.className='show'+(error?' error':'');
  clearTimeout(toastTimer); toastTimer=setTimeout(()=>toast.className='',4500);
}
async function api(path, options={}){
  const headers = new Headers(options.headers || {});
  if (state.me && options.method && options.method !== 'GET') headers.set('X-CSRF-Token',state.me.csrf);
  if (options.json !== undefined){headers.set('Content-Type','application/json'); options.body=JSON.stringify(options.json)}
  const response=await fetch(path,{...options,headers,credentials:'same-origin'});
  const data=await response.json().catch(()=>({detail:'Unexpected server response'}));
  if (!response.ok){
    const detail=Array.isArray(data.detail)?data.detail.map(x=>x.msg).join('; '):data.detail;
    throw new Error(detail||'Request failed');
  }
  return data;
}
function fmt(value){
  if(!value)return '—';
  return new Intl.DateTimeFormat(undefined,{dateStyle:'medium',timeStyle:'short',timeZone:state.me?.timezone||'UTC'}).format(new Date(value));
}
function pill(value){
  const good=['delivered','accepted','ready','done','simulated'].includes(value);
  const warn=['writing','waiting_approval','scheduled','pending','generating','sending','retry','unknown','paused'].includes(value);
  const bad=['failed','bounced','complained','cancelled'].includes(value);
  return '<span class="pill '+(good?'good':warn?'warn':bad?'bad':'')+'">'+esc(String(value).replaceAll('_',' '))+'</span>';
}
function btn(label,action,extra='',cls='btn'){return '<button type="button" class="'+cls+'" data-action="'+action+'" '+extra+'>'+label+'</button>'}
function pageHead(kicker,title,description,action=''){
  return '<div class="page-head"><div class="stack"><span class="eyebrow">'+kicker+'</span><h1>'+title+'</h1><p class="muted">'+description+'</p></div>'+action+'</div>';
}
function shell(content,active){
  const nav=[['overview','Overview','overview'],['customers','Customers','customers'],['campaigns','Campaigns','campaigns'],['activity','Activity','activity'],['settings','Settings','settings']];
  const html='<div class="shell"><aside class="sidebar">'+brand()+'<div><div class="nav-label">Workspace</div><nav class="nav">'+
    nav.map(([id,label,ico])=>'<a href="#'+id+'" class="'+(active===id?'active':'')+'">'+icon(ico)+label+'</a>').join('')+
    '</nav></div><div class="side-bottom"><div class="small muted">Signed in as</div><strong>'+esc(state.me.email)+'</strong>'+
    btn('Sign out','logout','','btn ghost')+'</div></aside><div class="main"><header class="topbar"><span class="small">'+esc(state.me.business)+'</span><div class="row">'+
    '<span class="pill '+(state.me.live?'good':'warn')+'">'+(state.me.live?'Real sending':'Practice mode')+'</span>'+
    btn('Sign out','logout','','btn ghost tiny')+'</div></header><main class="content">'+content+'</main></div></div>';
  // Redraw only when something changed, so the page does not jump while it refreshes itself.
  if(html!==state.drawn||!root.querySelector('.shell')){root.innerHTML=html;state.drawn=html}
}
function auth(){
  const register=state.auth==='register';
  root.innerHTML='<div class="auth"><section class="auth-story">'+brand()+
    '<div class="stack"><span class="eyebrow">Customer communications</span><h1>Thoughtful reminders, from draft to delivery.</h1>'+
    '<p class="story-extra">Import your customer list, review personalized messages and follow every reminder through its lifecycle.</p></div>'+
    '<p class="small story-extra">English and Urdu · Reviewed before sending</p></section><section class="auth-form"><div class="auth-box">'+
    '<div class="stack"><span class="eyebrow">Your workspace</span><h2>'+(register?'Create a business account':'Welcome back')+'</h2>'+
    '<p class="muted">'+(register?'Set up a workspace for your business.':'Sign in to manage your reminders.')+'</p></div>'+
    '<div class="tabs">'+btn('Sign in','auth-login','',''+(!register?'active':''))+btn('Create account','auth-register','',''+(register?'active':''))+'</div>'+
    '<form id="auth-form" class="fields">'+(register?
      '<label class="field">Business name<input name="business" required minlength="2" maxlength="120" autocomplete="organization"></label>'+
      '<label class="field">Business timezone<input name="timezone" required value="'+esc(Intl.DateTimeFormat().resolvedOptions().timeZone||'UTC')+'"><span class="muted small">Use an IANA name such as Asia/Karachi.</span></label>':'')+
    '<label class="field">Email<input name="email" type="email" required autocomplete="email"></label>'+
    '<label class="field">Password<input name="password" type="password" required '+(register?'minlength="12"':'')+' maxlength="128" autocomplete="'+(register?'new-password':'current-password')+'">'+(register?'<span class="muted small">At least 12 characters.</span>':'')+'</label>'+
    (register?'<label class="field">Invitation code (optional)<input name="code" autocomplete="off"><span class="muted small">Without a code you get practice mode: everything works, but no real email is sent.</span></label>':'')+
    '<button class="btn" type="submit">'+(register?'Create workspace':'Sign in')+'</button></form></div></section></div>';
  root.querySelectorAll('.tabs button').forEach(b=>b.className=(b.dataset.action===(register?'auth-register':'auth-login')?'active':''));
}
function campaignTable(items){
  if(!items.length)return '<div class="empty">'+icon('campaigns')+'<h3>No campaigns yet</h3><p>Create your first reminder campaign after importing customers.</p>'+btn('Create campaign','go-new')+'</div>';
  return '<div class="table-wrap"><table><thead><tr><th>Campaign</th><th>Send time</th><th>Emails</th><th>Status</th><th></th></tr></thead><tbody>'+
    items.map(c=>'<tr><td><strong>'+esc(c.name)+'</strong><span class="muted small">'+esc(c.kind)+'</span></td><td>'+esc(fmt(c.send_at))+'</td><td>'+c.total+'</td><td>'+pill(c.status)+'</td><td><a href="#campaign/'+esc(c.id)+'">View</a></td></tr>').join('')+
    '</tbody></table></div>';
}
async function overview(){
  const [items,summary]=await Promise.all([api('/api/campaigns?limit=8'),api('/api/summary')]); const c=summary.counts;
  const total=Object.values(c).reduce((a,b)=>a+b,0);
  const metrics=[['Campaigns',summary.campaigns],['Emails',total],['Waiting to be sent',(c.pending||0)+(c.generating||0)+(c.ready||0)+(c.retry||0)+(c.sending||0)],
    [state.me.live?'Sent':'Sent (practice)',(c.accepted||0)+(c.delivered||0)+(c.simulated||0)],['Needs attention',(c.failed||0)+(c.unknown||0)+(c.bounced||0)+(c.complained||0)]];
  return '<section class="banner"><div class="stack"><span class="eyebrow">Reminder workspace</span><h1>Overview</h1>'+
    '<p>Manage customer lists and review reminders before they go out.</p></div>'+btn(icon('plus')+' New campaign','go-new')+'</section>'+
    (state.me.live?'':'<div class="notice warn">Practice mode: every step works, but no real email leaves the system.'+(state.me.unlocked?'':' Enter an invitation code in <a href="#settings">Settings</a> to send real email.')+'</div><br>')+
    (state.me.ai?'':'<div class="notice warn">AI writing is not connected yet, so emails use a fixed template.</div><br>')+
    (state.me.paused?'<div class="notice warn">All sending is paused for this business. '+btn('Resume sending','business-resume','','btn secondary tiny')+'</div><br>':'')+
    '<div class="metrics">'+metrics.map(([label,n])=>'<div class="metric"><span class="small">'+label+'</span><strong>'+n+'</strong></div>').join('')+'</div>'+
    '<section class="panel"><div class="panel-head"><h2>Recent campaigns</h2><a href="#campaigns">View all</a></div>'+campaignTable(items.slice(0,8))+'</section>'+
    '<section class="panel"><h2>How it works</h2><br><div class="steps">'+
    [['1','Import customers','Upload a CSV or Excel file and review any invalid rows.'],['2','Create and review','Choose a reminder type and send time. Review the drafts before approval.'],['3','Track results','Follow each message and export the campaign results.']].map(([n,t,d])=>'<div class="step"><b>'+n+'</b><div><h3>'+t+'</h3><p class="muted small">'+d+'</p></div></div>').join('')+'</div></section>';
}
async function customers(){
  const [items,blocks,summary]=await Promise.all([api('/api/uploads?offset='+state.listOffset),api('/api/blocks'),api('/api/summary')]);
  return pageHead('Data intake','Customers','Import and inspect customer lists before creating a campaign.')+
    '<section class="panel"><div class="panel-head"><h2>Upload a customer list</h2><a href="/static/sample.csv" download>Download sample CSV</a></div>'+
    '<form id="upload-form" class="drop"><h3>CSV or Excel workbook</h3><p class="muted small">Up to 4.3 MB and 50,000 rows. Required columns are email, name, and reference or due_date.</p>'+
    '<label class="field">Choose file<input name="file" type="file" accept=".csv,.xlsx" required></label><button class="btn" type="submit">Check and import</button></form></section>'+
    '<section class="panel"><div class="panel-head"><h2>Or type one customer</h2></div><form id="customer-form" class="fields">'+
    '<div class="two-col"><label class="field">Name<input name="name" required maxlength="120"></label><label class="field">Email<input name="email" type="email" required></label>'+
    '<label class="field">Invoice or appointment number<input name="reference" maxlength="100"></label><label class="field">Due or appointment date<input name="due_date" type="date"></label>'+
    '<label class="field">Amount<input name="amount" inputmode="decimal" placeholder="e.g. 2500"></label><label class="field">Currency<input name="currency" maxlength="3" placeholder="e.g. PKR"></label>'+
    '<label class="field">Language<select name="language"><option value="en">English</option><option value="ur">Urdu</option></select></label></div>'+
    '<p class="muted small">Give a number, a date, or both. An amount also needs a currency.</p><div><button class="btn secondary" type="submit">Add customer</button></div></form></section>'+
    '<section class="panel"><div class="panel-head"><h2>Imported lists</h2></div>'+
    (items.length?'<div class="table-wrap"><table><thead><tr><th>File</th><th>Valid</th><th>Errors</th><th>Imported</th><th></th></tr></thead><tbody>'+
    items.map(u=>'<tr><td><strong>'+esc(u.filename)+'</strong></td><td>'+u.valid+'</td><td>'+(u.total-u.valid)+'</td><td>'+esc(fmt(u.created_at))+'</td><td><a href="#upload/'+esc(u.id)+'">Inspect</a></td></tr>').join('')+
    '</tbody></table></div>':'<div class="empty">'+icon('file')+'<p>No lists have been imported yet.</p></div>')+pagination(state.listOffset,summary.uploads,'list')+'</section>'+
    '<section class="panel"><div class="panel-head"><h2>Blocked addresses</h2></div>'+
    '<form id="block-form" class="fields"><label class="field">Email to block<input type="email" name="email" required></label>'+
    '<div><button class="btn secondary" type="submit">Block address</button></div></form><br>'+
    (blocks.length?'<div class="table-wrap"><table><thead><tr><th>Address</th><th>Reason</th></tr></thead><tbody>'+
    blocks.map(b=>'<tr><td>'+esc(b.email)+'</td><td>'+esc(b.reason)+'</td></tr>').join('')+'</tbody></table></div>':
    '<p class="muted small">No addresses are blocked.</p>')+'</section>';
}
async function uploadDetail(id){
  const u=await api('/api/uploads/'+id);
  const rows=await api('/api/uploads/'+id+'/rows?offset='+state.rowOffset+'&limit=50');
  return pageHead('Import review',esc(u.filename),u.valid+' valid rows of '+u.total, '<div class="row"><a class="btn secondary" href="#customers">Back to customers</a>'+(u.valid?'<a class="btn" href="#new/'+esc(u.id)+'">Create campaign</a>':'')+'</div>')+
    '<section class="panel"><div class="table-wrap"><table><thead><tr><th>Row</th><th>Customer</th><th>Reference</th><th>Language</th><th>Validation</th></tr></thead><tbody>'+
    rows.map(r=>'<tr><td>'+r.row_number+'</td><td><strong>'+esc(r.name)+'</strong><span class="muted small">'+esc(r.email)+'</span></td><td>'+esc(r.reference||r.due_date)+'</td><td>'+esc(r.language)+'</td><td>'+(r.error?'<span class="pill bad">'+esc(r.error)+'</span>':pill('valid'))+'</td></tr>').join('')+
    '</tbody></table></div>'+pagination(state.rowOffset,u.total,'rows')+'</section>';
}
async function newCampaign(selected){
  const uploads=await api('/api/uploads?limit=100');
  if(selected&&!uploads.some(u=>u.id===selected))uploads.unshift(await api('/api/uploads/'+selected));
  const available=uploads.filter(u=>u.valid>0);
  const date=new Date(); date.setSeconds(0,0);
  const local=new Date(date.getTime()-date.getTimezoneOffset()*60000).toISOString().slice(0,16);
  return pageHead('Campaign setup','New campaign','Create drafts from a validated customer list.')+
    (available.length?'': '<div class="notice warn">Import a customer list first. <a href="#customers">Go to Customers</a></div><br>')+
    '<section class="panel"><form id="campaign-form" class="fields">'+
    '<label class="field">Campaign name<input name="name" required minlength="2" maxlength="120" placeholder="e.g. March invoice reminders"></label>'+
    '<label class="field">Customer list<select name="upload_id" required><option value="">Select a list</option>'+
    available.map(u=>'<option value="'+esc(u.id)+'" '+(u.id===selected?'selected':'')+'>'+esc(u.filename)+' · '+u.valid+' valid</option>').join('')+'</select></label>'+
    '<div class="two-col"><label class="field">Reminder type<select name="kind"><option value="invoice">Invoice</option><option value="appointment">Appointment</option><option value="general">General</option></select></label>'+
    '<label class="field">Send time<input name="send_at" type="datetime-local" value="'+local+'" required></label></div>'+
    '<p class="muted small">The time you enter is your device’s local time. '+esc(hoursText())+' Large lists continue on the next days if the daily limit is reached.</p>'+
    '<label class="field">Writing instructions<textarea name="instruction" required minlength="3" maxlength="1000" placeholder="Use a warm, respectful tone and keep the message brief."></textarea></label>'+
    '<p class="muted small">Do not include customer details in the instructions. Language is taken from each imported row.</p>'+
    '<label class="check"><input type="checkbox" name="permission" required>I have permission to contact these customers about these reminders.</label>'+
    '<label class="check"><input type="checkbox" name="skip_recent" checked>Skip customers already reminded about the same invoice or appointment within 7 days.</label>'+
    '<div class="row"><button class="btn" type="submit" '+(!available.length?'disabled':'')+'>Generate drafts</button><a class="btn secondary" href="#campaigns">Cancel</a></div></form></section>';
}
function hoursText(){
  const {send_from_hour:from,send_to_hour:to,timezone}=state.me;
  return from===0&&to===24?'Emails may be sent at any hour.':'Emails are sent only between '+from+':00 and '+to+':00 ('+timezone+').';
}
function pagination(offset,total,kind){
  return '<div class="pagination"><span class="muted small">'+(total?offset+1:0)+'–'+Math.min(offset+50,total)+' of '+total+'</span><div class="row">'+
    btn('Previous',kind+'-prev',offset===0?'disabled':'','btn secondary tiny')+
    btn('Next',kind+'-next',offset+50>=total?'disabled':'','btn secondary tiny')+'</div></div>';
}
async function campaignList(){
  const [items,summary]=await Promise.all([api('/api/campaigns?offset='+state.listOffset),api('/api/summary')]);
  return pageHead('Workspace','Campaigns','Review campaign schedules and results.',btn(icon('plus')+' New campaign','go-new'))+
    '<section class="panel">'+campaignTable(items)+pagination(state.listOffset,summary.campaigns,'list')+'</section>';
}
async function campaignDetail(id){
  const [c,jobs]=await Promise.all([api('/api/campaigns/'+id),api('/api/campaigns/'+id+'/jobs?state='+state.filter+'&offset='+state.offset+'&limit=50')]);
  state.current=c;
  const actions=[];
  if(c.status==='waiting_approval')actions.push(btn('Approve and schedule','campaign-approve','data-id="'+esc(id)+'"'));
  if(c.status==='scheduled')actions.push(btn('Pause','campaign-pause','data-id="'+esc(id)+'"','btn secondary'));
  if(c.status==='paused')actions.push(btn('Resume','campaign-resume','data-id="'+esc(id)+'"'));
  if(['writing','waiting_approval','scheduled','paused'].includes(c.status))actions.push(btn('Cancel campaign','campaign-cancel','data-id="'+esc(id)+'"','btn secondary'));
  const metrics=Object.entries(c.counts).map(([k,v])=>'<button type="button" class="metric'+(state.filter===k?' chosen':'')+'" data-action="filter" data-state="'+esc(k)+'" aria-pressed="'+(state.filter===k)+'"><span class="small">'+esc(k.replaceAll('_',' '))+'</span><strong>'+v+'</strong></button>').join('');
  const shown=state.filter?(c.counts[state.filter]||0):c.total;
  const waiting=(c.counts.pending||0)+(c.counts.generating||0);
  return pageHead('Campaign detail',esc(c.name),'Scheduled for '+esc(fmt(c.send_at))+' · '+esc(state.me.timezone),pill(c.status))+
    '<div class="row">'+actions.join('')+'<a class="btn secondary" href="/api/campaigns/'+esc(id)+'/export">Export results</a></div><br>'+
    (c.status==='writing'?'<div class="notice">'+(state.me.ai?'The AI is writing the emails. ':'Preparing the emails. ')+(c.total-waiting)+' of '+c.total+' are ready. This page updates itself.</div><br>':'')+
    (c.status==='scheduled'?'<div class="notice">'+(c.due?'Sending now. ':'Approved. Sending starts '+esc(fmt(c.send_at))+'. ')+esc(hoursText())+'</div><br>':'')+
    (c.status==='waiting_approval'?'<div class="notice">Read the emails below. Edit or rewrite any of them, then approve. Nothing is sent before you approve.</div><br>'+(c.days>1?'<div class="notice warn">The daily limit spreads this campaign over about '+c.days+' days.</div><br>':''):'')+
    (state.me.paused?'<div class="notice warn">All sending is paused. Resume it on the Activity page.</div><br>':'')+
    '<div class="metrics">'+metrics+'</div><section class="panel"><div class="panel-head"><h2>Messages</h2>'+(state.filter?btn('Show all','filter','data-state=""','btn secondary tiny'):'<span class="muted small">Select a number above to filter</span>')+'</div><div class="stack">'+
    jobs.map(j=>'<article class="job-card"><div class="row between"><div><h3>'+esc(j.name)+'</h3><p class="muted small">'+esc(j.email)+' · '+esc(j.language)+'</p></div>'+pill(j.state)+'</div>'+
      (j.subject?'<strong>'+esc(j.subject)+'</strong><div class="job-body '+(j.language==='ur'?'rtl':'')+'">'+esc(j.body)+'</div><span class="muted small">Written by '+esc(j.writer)+'</span>':'')+
      (j.reason?'<p class="muted small">'+esc(j.reason)+(['ready','retry','pending'].includes(j.state)?' · next try '+esc(fmt(j.next_at)):'')+'</p>':'')+
      (j.history.length?'<p class="muted small">History: '+j.history.map(h=>'attempt '+h.number+' '+esc(h.outcome)+' ('+esc(fmt(h.at))+')').join(' → ')+'</p>':'')+
      '<div class="row">'+(c.status==='waiting_approval'&&j.state==='ready'?btn('Edit','edit-job','data-id="'+esc(j.id)+'"','btn secondary tiny')+btn('Rewrite','job-rewrite','data-id="'+esc(j.id)+'"','btn secondary tiny'):'')+
      (['pending','generating','ready','retry'].includes(j.state)?btn('Mark paid / resolved','job-paid','data-id="'+esc(j.id)+'"','btn secondary tiny'):'')+
      (['unknown','failed'].includes(j.state)&&['scheduled','paused','done'].includes(c.status)?btn('Send again','job-resend','data-id="'+esc(j.id)+'"','btn secondary tiny'):'')+
      (j.state==='unknown'?btn('Close without resend','job-close','data-id="'+esc(j.id)+'"','btn secondary tiny'):'')+'</div></article>').join('')+
    '</div>'+pagination(state.offset,shown,'jobs')+'</section>';
}
async function activity(){
  const entries=await api('/api/audit');
  return pageHead('Workspace history','Activity','Recent actions recorded for this business.',btn(state.me.paused?'Resume all sending':'Pause all sending',state.me.paused?'business-resume':'business-pause','','btn secondary'))+
    '<section class="panel"><div class="table-wrap"><table><thead><tr><th>Action</th><th>Time</th><th>Target</th></tr></thead><tbody>'+
    entries.map(a=>'<tr><td>'+esc(a.action.replaceAll('_',' '))+'</td><td>'+esc(fmt(a.created_at))+'</td><td class="mono">'+esc(a.target||'—')+'</td></tr>').join('')+
    '</tbody></table></div></section>';
}
async function settingsPage(){
  const m=state.me;
  const hours=(from,to,chosen)=>Array.from({length:to-from+1},(_,i)=>from+i).map(h=>'<option value="'+h+'" '+(h===chosen?'selected':'')+'>'+String(h).padStart(2,'0')+':00</option>').join('');
  return pageHead('Workspace','Settings','Rules that apply to every campaign of '+esc(m.business)+'.')+
    '<section class="panel"><form id="settings-form" class="fields">'+
    '<label class="field">Business time zone<input name="timezone" required value="'+esc(m.timezone)+'"><span class="muted small">For example Asia/Karachi.</span></label>'+
    '<div class="two-col"><label class="field">Send emails from<select name="send_from_hour">'+hours(0,23,m.send_from_hour)+'</select></label>'+
    '<label class="field">Until<select name="send_to_hour">'+hours(1,24,m.send_to_hour)+'</select></label></div>'+
    '<p class="muted small">Outside these hours, approved emails wait. Choose 00:00 to 24:00 to send at any time.</p>'+
    (m.unlocked?'<div class="notice">'+(m.live?'Real sending is on, up to '+m.daily_limit+' emails a day.':'This business is allowed to send real email, but the server is in practice mode.')+'</div>':
      '<label class="field">Invitation code<input name="code" autocomplete="off"><span class="muted small">Unlocks real sending. Leave empty to stay in practice mode.</span></label>')+
    '<div><button class="btn" type="submit">Save settings</button></div></form></section>'+
    '<section class="panel"><h2>AI writing</h2><br><p class="muted">'+(m.ai?'Connected to <strong>'+esc(m.ai)+'</strong>. Customer names, emails, dates and amounts are never sent to it.':'Not connected. Emails use a fixed template until the server has an AI key.')+'</p></section>';
}
async function render(){
  const version=++renderVersion;
  if(!state.me){auth();return}
  const route=(location.hash.slice(1)||'overview').split('/');
  const key=route.join('/');
  if(state.route!==key){state.offset=0;state.rowOffset=0;state.listOffset=0;state.filter='';state.route=key}
  try{
    let content, active=route[0];
    if(route[0]==='customers')content=await customers();
    else if(route[0]==='upload'&&route[1]){content=await uploadDetail(route[1]);active='customers'}
    else if(route[0]==='campaigns')content=await campaignList();
    else if(route[0]==='new'){content=await newCampaign(route[1]);active='campaigns'}
    else if(route[0]==='campaign'&&route[1]){content=await campaignDetail(route[1]);active='campaigns'}
    else if(route[0]==='activity')content=await activity();
    else if(route[0]==='settings')content=await settingsPage();
    else{content=await overview();active='overview'}
    if(version===renderVersion)shell(content,active);
  }catch(e){if(e.message==='Please sign in'){state.me=null;auth();return}
    if(version===renderVersion){notify(e.message,true);shell('<section class="panel"><h2>Unable to load this page</h2><p class="muted">Try returning to the overview.</p><a href="#overview">Overview</a></section>','')}}
}
function navigate(hash){if(location.hash===hash)render();else location.hash=hash}
function openEdit(job){
  dialog.innerHTML='<form id="edit-form" class="fields"><div class="row between"><h2>Edit draft</h2>'+btn('Close','close-dialog','','btn secondary tiny')+'</div>'+
    '<label class="field">Subject<input name="subject" required maxlength="200" value="'+esc(job.subject)+'"></label>'+
    '<label class="field">Message<textarea name="body" required maxlength="5000">'+esc(job.body)+'</textarea></label>'+
    '<input type="hidden" name="id" value="'+esc(job.id)+'"><button class="btn" type="submit">Save draft</button></form>';
  dialog.showModal();
}
document.addEventListener('click',async event=>{
  const b=event.target.closest('[data-action]'); if(!b)return;
  const action=b.dataset.action, id=b.dataset.id;
  try{
    if(action==='auth-login'||action==='auth-register'){state.auth=action==='auth-login'?'login':'register';auth()}
    else if(action==='go-new')navigate('#new');
    else if(action==='close-dialog')dialog.close();
    else if(action==='filter'){state.filter=state.filter===b.dataset.state?'':b.dataset.state;state.offset=0;await render()}
    else if(action==='logout'){await api('/api/logout',{method:'POST'});state.me=null;state.route='';auth()}
    else if(action.startsWith('campaign-')){
      const verb=action.slice(9);
      if(verb==='approve'&&!confirm('Approve these drafts and schedule sending?'))return;
      if(verb==='cancel'&&!confirm('Cancel unsent messages in this campaign?'))return;
      b.disabled=true;
      await api('/api/campaigns/'+id+'/'+verb,{method:'POST'});notify('Campaign updated');await render();restUntil=0;advance();
    }else if(action.startsWith('job-')){
      const verb=action.slice(4);
      const question={paid:'Mark this reminder as resolved and stop it?',close:'Close this email without sending it again?',
        resend:'Send this email again? If the first one did leave, the customer will receive it twice.'}[verb];
      if(question&&!confirm(question))return;
      await api('/api/jobs/'+id+'/'+verb,{method:'POST'});notify('Email updated');await render();restUntil=0;advance();
    }else if(action.startsWith('business-')){
      const verb=action.slice(9);await api('/api/business/'+verb,{method:'POST'});state.me=await api('/api/me');notify('Sending preference updated');await render();
    }else if(action==='edit-job'){
      const c=await api('/api/campaigns/'+state.current.id+'/jobs?state='+state.filter+'&offset='+state.offset+'&limit=50');
      const job=c.find(x=>x.id===id);if(job)openEdit(job);
    }else if(action.startsWith('rows-')||action.startsWith('jobs-')||action.startsWith('list-')){
      const key=action.startsWith('rows-')?'rowOffset':action.startsWith('list-')?'listOffset':'offset';
      state[key]=Math.max(0,state[key]+(action.endsWith('next')?50:-50));await render();
    }
  }catch(e){b.disabled=false;notify(e.message,true)}
});
document.addEventListener('submit',async event=>{
  const form=event.target; if(!['auth-form','upload-form','campaign-form','edit-form','block-form','customer-form','settings-form'].includes(form.id))return;
  event.preventDefault(); const submit=form.querySelector('[type=submit]'); if(submit)submit.disabled=true;
  const data=Object.fromEntries(new FormData(form));
  try{
    if(form.id==='auth-form'){
      await api('/api/'+state.auth,{method:'POST',json:data});state.me=await api('/api/me');state.route='';navigate('#overview');
    }else if(form.id==='upload-form'){
      const u=await api('/api/uploads',{method:'POST',body:new FormData(form)});notify('Import complete');navigate('#upload/'+u.id);
    }else if(form.id==='customer-form'){
      const u=await api('/api/customers',{method:'POST',json:data});notify('Customer added');navigate('#new/'+u.id);
    }else if(form.id==='settings-form'){
      data.send_from_hour=Number(data.send_from_hour);data.send_to_hour=Number(data.send_to_hour);
      await api('/api/settings',{method:'POST',json:data});state.me=await api('/api/me');notify('Settings saved');await render();
    }else if(form.id==='block-form'){
      await api('/api/blocks',{method:'POST',json:data});notify('Address blocked');await render();
    }else if(form.id==='campaign-form'){
      data.send_at=new Date(data.send_at).toISOString();data.permission=!!data.permission;data.skip_recent=!!data.skip_recent;
      if(!form.dataset.requestKey)form.dataset.requestKey=crypto.randomUUID();
      data.request_key=form.dataset.requestKey;
      const c=await api('/api/campaigns',{method:'POST',json:data});notify('Campaign created');navigate('#campaign/'+c.id);
    }else{
      await api('/api/jobs/'+data.id,{method:'PATCH',json:{subject:data.subject,body:data.body}});
      dialog.close();notify('Draft saved');await render();
    }
  }catch(e){notify(e.message,true)}finally{if(submit)submit.disabled=false}
});
window.addEventListener('hashchange',render);
// While a campaign is open, keep its work moving and show the newest results.
let advancing=false, restUntil=0;
async function advance(){
  const c=state.current;
  if(advancing||Date.now()<restUntil||!state.me||!c||document.hidden||dialog.open||location.hash!=='#campaign/'+c.id)return;
  if(c.status!=='writing'&&!(c.status==='scheduled'&&c.due))return;
  advancing=true;
  try{
    const r=await api('/api/work',{method:'POST'});
    if(!r.written&&!r.sent&&!r.busy)restUntil=Date.now()+20000; // nothing to do, so ask less often
    if(!dialog.open&&location.hash==='#campaign/'+c.id)await render()}
  catch(_){/* the next try or the schedule will continue */}
  finally{advancing=false}
}
setInterval(advance,3000);
setInterval(()=>{if(state.me&&location.hash.startsWith('#campaign/')&&!dialog.open&&!document.hidden&&!advancing)render()},5000);
(async()=>{try{state.me=await api('/api/me')}catch(_){state.me=null}await render()})();
