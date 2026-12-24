/* Co-Do single translation engine, v2.7.5.3.
 * Replaces all previous i18n.js code. Do not append the older add-on.
 */
(()=>{'use strict';
let language='nl',dictionary={},packs=[],observer=null,applying=false;
const sourceText=new WeakMap(),renderedText=new WeakMap();
const sourceAttrs=new WeakMap(),renderedAttrs=new WeakMap();
const IGNORE='.task .star,.task .more,.task .check,.task .taskSelect,.task .name,.task .meta,#lists .listName,#who,#members b,#userList b,#trashList b,#activityList b,#recoveryCodeValue,#languageSelect,#languageManageList';
const labels={
 'Mijn dag':['My day','Mein Tag'],'Toegewezen':['Assigned','Zugewiesen'],
 'Toegewezen aan mij':['Assigned to me','Mir zugewiesen'],
 'Belangrijk':['Important','Wichtig'],'Gepland':['Planned','Geplant'],
 'Alle taken':['All tasks','Alle Aufgaben'],'Afgerond':['Completed','Abgeschlossen'],
 'Afgeronde taken':['Completed tasks','Abgeschlossene Aufgaben'],
 'Beheeropties':['Admin options','Verwaltung'],
 'Gebruikersmenu':['User menu','Benutzermenü'],
 'Talen beheren':['Manage languages','Sprachen verwalten'],
 'Activiteit':['Activity','Aktivität'],'Prullenbak':['Trash','Papierkorb'],
 'Wachtwoord wijzigen':['Change password','Passwort ändern'],
 'Herstelcode maken':['Generate recovery code','Wiederherstellungscode erstellen'],
 'Afmelden':['Sign out','Abmelden']};
const reverse=new Map();for(const [source,values] of Object.entries(labels))for(const value of values)reverse.set(value,source);
const ignore=el=>!!el?.closest?.(IGNORE);
const canonical=text=>reverse.get(text)||text;
/** Translate a Dutch UI phrase using the active language dictionary and fallbacks. */
function translate(value){const text=String(value),trim=text.trim();if(!trim||language==='nl')return text;
 let translated=dictionary[trim];if(!translated){const known=labels[trim];if(known)translated=known[language==='de'?1:0]}
 if(!translated){const completed=trim.match(/^Afgeronde taken \((\d+)\)$/);if(completed)translated=(dictionary['Afgeronde taken']||labels['Afgeronde taken'][language==='de'?1:0])+' ('+completed[1]+')'}
 return typeof translated==='string'&&translated.trim()?text.replace(trim,translated):text;
}
// Translate only a known interface phrase. Icons and surrounding whitespace stay intact.
/** Translate a DOM text node while preserving icons and its original source text. */
function translateNode(node){const el=node.parentElement;if(!el||ignore(el)||['SCRIPT','STYLE','TEXTAREA','OPTION'].includes(el.tagName))return;
 const current=node.nodeValue;if(!current.trim())return;
 let source=sourceText.get(node),last=renderedText.get(node);
 if(source===undefined||current!==last&&current!==source){source=current;sourceText.set(node,source)}
 const m=source.match(/^(\s*[☀★◷☷✓👤⚙🗑🔑🛟🌐⇩⤓]*\s*)(.*?)(\s*)$/u);
 const prefix=m?.[1]||'',core=m?.[2]||source,suffix=m?.[3]||'';
 const base=canonical(core.trim());const key=base;
 const candidate=translate(key);const target=(candidate!==key||language==='nl')?prefix+candidate+suffix:translate(source);
 if(current!==target)node.nodeValue=target;renderedText.set(node,target);
}
/** Translate supported accessibility labels, placeholders and titles. */
function translateAttributes(el){if(!el.getAttribute||ignore(el))return;
 let sources=sourceAttrs.get(el),rendered=renderedAttrs.get(el);
 if(!sources){sources={};sourceAttrs.set(el,sources)}if(!rendered){rendered={};renderedAttrs.set(el,rendered)}
 for(const attr of ['placeholder','title','aria-label']){
  if(!el.hasAttribute(attr))continue;const current=el.getAttribute(attr);
  if(sources[attr]===undefined||current!==rendered[attr]&&current!==sources[attr])sources[attr]=current;
  const target=translate(sources[attr]);if(current!==target)el.setAttribute(attr,target);rendered[attr]=target;
 }
}
/** Traverse interface nodes and apply translations while guarding observer recursion. */
function localize(root=document.body){if(!root||applying)return;applying=true;try{
 const walker=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);let node;
 while((node=walker.nextNode()))translateNode(node);
 translateAttributes(root);for(const el of root.querySelectorAll?.('[placeholder],[title],[aria-label]')||[])translateAttributes(el);
}finally{applying=false}}
/** Load/select a language and optionally persist the user preference. */
async function setLanguage(code,persist=false){let next={};if(code==='en'||code==='de'){
 const response=await fetch('/'+code+'.json',{cache:'no-store'});if(!response.ok)throw Error('Cannot load language '+code);next=await response.json();
}else if(code!=='nl'){const pack=packs.find(p=>p.code===code);if(!pack)throw Error('Unknown language '+code);next=pack.translations||{}}
 if(persist)await window.api('/api/languages/select',{method:'POST',body:JSON.stringify({language:code})});
 language=code;dictionary=next;document.documentElement.lang=code;localize();
}
/** Render administrator controls for imported language packs. */
function renderManage(){const box=document.getElementById('languageManageList');if(!box)return;box.replaceChildren();for(const pack of packs){const row=document.createElement('div');row.className='languageManageRow';const name=document.createElement('span');name.textContent=pack.name+' ('+pack.code+')';const remove=document.createElement('button');remove.type='button';remove.textContent=translate('Verwijderen');remove.dataset.removeLang=pack.code;row.append(name,remove);box.append(row)}}
/** Initialize language options, import/export controls, and the translation observer. */
async function init(){const session=await fetch('/api/session').then(r=>r.json());if(!session.authenticated){localize();return}
 const response=await fetch('/api/languages').then(r=>r.json());packs=await fetch('/api/languages/installed').then(r=>r.json());
 const selector=document.getElementById('languageSelect');if(!selector)return;selector.replaceChildren();for(const item of response.languages){const option=document.createElement('option');option.value=item.code;option.textContent=item.name;selector.append(option)}selector.value=response.selected;
 selector.addEventListener('change',async()=>{try{await setLanguage(selector.value,true)}catch(error){alert(error.message)}});
 const manage=document.getElementById('languageManageBtn');if(manage){manage.classList.toggle('hidden',!session.user.is_admin);manage.addEventListener('click',()=>{renderManage();document.getElementById('languageManageDlg').showModal()})}
 document.getElementById('languageTemplateBtn')?.addEventListener('click',()=>{const a=document.createElement('a');a.href='/nl-template.json';a.download='co-do-language-template.json';a.click()});
 document.getElementById('languageFile')?.addEventListener('change',async event=>{const file=event.target.files[0];if(!file)return;try{if(file.size>150000)throw Error('File too large');const pack=JSON.parse(await file.text());const result=await window.api('/api/languages/import',{method:'POST',body:JSON.stringify(pack)});alert('Language imported: '+result.language);location.reload()}catch(error){alert('Import failed: '+error.message)}finally{event.target.value=''}});
 document.getElementById('languageManageList')?.addEventListener('click',async event=>{const button=event.target.closest('[data-remove-lang]');if(!button)return;if(!confirm('Remove language '+button.dataset.removeLang+'?'))return;await window.api('/api/languages/'+button.dataset.removeLang,{method:'DELETE'});location.reload()});
 await setLanguage(response.selected);
 // One observer only. Our own translations are ignored by the applying flag.
 observer=new MutationObserver(changes=>{if(applying)return;if(changes.some(m=>m.type==='childList'||m.type==='characterData'))localize()});observer.observe(document.body,{childList:true,characterData:true,subtree:true});
}
window.CODO_I18N={translate,setLanguage,localize};
window.addEventListener('DOMContentLoaded',()=>{let tries=0;const timer=setInterval(()=>{if(typeof window.api==='function'){clearInterval(timer);init().catch(console.error)}else if(++tries>60){clearInterval(timer);console.error('Co-Do API not ready')}},100)});
})();

/* Co-Do mobile sidebar: dismiss on backdrop, outside click, or Escape. */
(()=>{'use strict';
 const sidebar=document.querySelector('aside');
 const menu=document.getElementById('menu');
 if(!sidebar||!menu)return;
 const backdrop=document.createElement('div');
 backdrop.className='codoSidebarBackdrop';
 backdrop.setAttribute('aria-hidden','true');
 document.body.appendChild(backdrop);
 /** Determine whether the mobile sidebar layout is active. */
  const mobile=()=>window.matchMedia('(max-width:720px)').matches;
 /** Synchronize sidebar backdrop visibility and accessibility state. */
function sync(){
  const open=mobile()&&sidebar.classList.contains('open');
  backdrop.classList.toggle('visible',open);
  menu.setAttribute('aria-expanded',String(open));
 }
 /** Close the mobile sidebar and update its backdrop. */
function close(){sidebar.classList.remove('open');sync()}
 backdrop.addEventListener('click',close);
 document.addEventListener('pointerdown',event=>{
  if(!mobile()||!sidebar.classList.contains('open'))return;
  if(sidebar.contains(event.target)||menu.contains(event.target)||backdrop.contains(event.target))return;
  close();
 },true);
 document.addEventListener('keydown',event=>{if(event.key==='Escape'&&mobile()&&sidebar.classList.contains('open')){close();menu.focus()}});
 menu.addEventListener('click',()=>queueMicrotask(sync));
 sidebar.addEventListener('click',event=>{if(event.target.closest('[data-v]'))queueMicrotask(sync)});
 /* Synchronize the backdrop after any sidebar state change. */
   new MutationObserver(sync).observe(sidebar,{attributes:true,attributeFilter:['class']});
   window.addEventListener('resize',sync);
 sync();
})();
