(()=>{'use strict';
const editor=document.querySelector('[data-listening-editor]');if(!editor)return;
const $=s=>editor.querySelector('[data-listening-'+s+']');
const form=editor.closest('form'),ru=document.documentElement.lang.startsWith('ru');
const say=(a,b)=>$('status').textContent=ru?a:b;
let busy=false,confirmed=false,currentId=$('id').value,spoken=false,poll=null,revision=0;
const zero='00000000000000000000000000000000';
function token(){return Array.from(crypto.getRandomValues(new Uint8Array(16)),v=>v.toString(16).padStart(2,'0')).join('');}
function normalizedText(){return $('text').value.replace(/\r\n/g,'\n').replace(/\r/g,'\n').trim();}
function textLength(){return Array.from(normalizedText()).length;}
function updateCount(){const count=textLength();$('count').textContent=(ru?'Символов: ':'Таңба саны: ')+count+' / 3000';$('count').style.color=count>3000?'#b91c1c':'';$('text').setAttribute('aria-invalid',String(count>3000));return count;}
function lengthMessage(){const count=updateCount();say('Для аудирования нужно 20–3000 символов; сейчас '+count+'. Текст сохранён: выберите полный фрагмент в пределах лимита.','Тыңдалым үшін 20–3000 таңба қажет; қазір '+count+'. Мәтін сақталды: шекке сай толық үзінді таңдаңыз.');}
function params(){return {id:currentId,subject_id:Number(form.elements.subject_id.value),grade:Number(form.elements.grade_level.value),text:normalizedText()};}
async function request(url,body){const result=await fetch(url,{method:body?'POST':'GET',credentials:'same-origin',headers:body?{'Content-Type':'application/json','X-Listening-CSRF':editor.dataset.csrf}:{},body:body?JSON.stringify(body):undefined});const data=await result.json();if(!result.ok){const error=new Error(typeof data.detail==='string'?data.detail:(ru?'Не удалось выполнить действие.':'Әрекет орындалмады.'));error.status=result.status;throw error;}return data;}
function state(row){
 if(row.id!==currentId)return;
 if(confirmed&&row.state==='ready')return;
 if(row.text!==normalizedText()||row.language!==editor.dataset.language){invalidated();return;}
 busy=row.state==='running';$('speak').disabled=busy;$('text').readOnly=busy;if($('saved'))$('saved').disabled=busy;editor.setAttribute('aria-busy',String(busy));
 if(busy){say('Создаётся аудио, подождите. Можно оставить эту вкладку открытой.','Аудио жасалуда, күте тұрыңыз. Бұл қойындыны ашық қалдыруға болады.');return;}
 clearInterval(poll);poll=null;
 if(row.budget){const button=form.querySelector('[data-generate]');button.dataset.quotaBlocked=row.budget.remaining>0?'0':'1';button.disabled=row.budget.remaining===0;$('budget').textContent=(ru?'Осталось запросов AI: ':'Қалған AI сұраулары: ')+row.budget.remaining;}
 if(row.state==='failed'){$('speak').disabled=false;currentId='';$('id').value='';const messages={speech_timeout:['Время озвучивания истекло. Сократите текст или повторите запрос.','Дыбыстау уақыты аяқталды. Мәтінді қысқартыңыз немесе қайталаңыз.'],speech_incomplete:['Запись не завершена. Сократите текст и озвучьте заново.','Жазба аяқталмады. Мәтінді қысқартып, қайта дыбыстаңыз.'],speech_too_long:['Запись слишком длинная. Сократите текст.','Жазба тым ұзақ. Мәтінді қысқартыңыз.'],speech_api:['Аудио API отклонил запрос. Администратору нужно проверить доступ к модели.','Аудио API сұрауды қабылдамады. Әкімші модельге қолжетімділікті тексеруі керек.'],speech_unavailable:['Ключ озвучивания не настроен. Обратитесь к администратору.','Дыбыстау кілті бапталмаған. Әкімшіге хабарласыңыз.']};const message=messages[row.error]||['Озвучивание не удалось. Повторите явно кнопкой «Озвучить текст».','Дыбыстау орындалмады. «Мәтінді дыбыстау» батырмасымен қайталаңыз.'];say(message[0]+' Квота освобождена.',message[1]+' Сұрау есептелмеді.');return;}
 if(row.state==='ready'||row.state==='confirmed'){
  $('preview').hidden=false;if($('player').getAttribute('src')!==row.audio_url){$('player').src=row.audio_url;spoken=false;}
  $('spoken').textContent=row.spoken_text||'';confirmed=row.state==='confirmed';$('id').value=currentId;
  $('confirm').disabled=confirmed||!spoken||!$('reviewed').checked;
  if(confirmed)say('Аудио подтверждено. Теперь создайте задания по этому тексту.','Аудио расталды. Енді осы мәтін бойынша тапсырмалар құрыңыз.');
  else say(row.matching_text?'Аудио готово. Прослушайте и подтвердите его.':'Аудио готово. Есть различия в произнесённом тексте: обязательно сверьте запись.',row.matching_text?'Аудио дайын. Тыңдап, растаңыз.':'Аудио дайын. Айтылған мәтінде айырмашылықтар бар: жазбаны міндетті түрде тексеріңіз.');
 }
}
function polling(id){clearInterval(poll);let count=0;poll=setInterval(async()=>{if(id!==currentId||++count>60){clearInterval(poll);if(id===currentId){busy=false;$('text').readOnly=false;$('speak').disabled=false;if($('saved'))$('saved').disabled=false;editor.setAttribute('aria-busy','false');say('Не удалось уточнить состояние. Обновите страницу и выберите сохранённую запись.','Күйін нақтылау мүмкін болмады. Бетті жаңартып, сақталған жазбаны таңдаңыз.');}return;}try{state(await request(editor.dataset.statusBase.replace(zero,id)));}catch(_){/* transient network failure: no new AI call */}},2000);}
function invalidated(){revision++;confirmed=false;spoken=false;currentId='';$('id').value='';$('reviewed').checked=false;$('player').pause();$('player').removeAttribute('src');$('preview').hidden=true;clearInterval(poll);poll=null;busy=false;$('speak').disabled=false;$('text').readOnly=false;editor.setAttribute('aria-busy','false');say('После изменения текста озвучьте и подтвердите его заново.','Мәтін өзгергеннен кейін оны қайта дыбыстап, растаңыз.');}
$('text').addEventListener('input',()=>{invalidated();if(updateCount()>3000)lengthMessage();});
$('enabled').addEventListener('change',()=>{$('body').hidden=!$('enabled').checked;$('text').disabled=false;$('id').disabled=false;});
if($('saved'))$('saved').addEventListener('change',async()=>{const id=$('saved').value;invalidated();if(!id)return;try{const row=await request(editor.dataset.statusBase.replace(zero,id));$('text').value=row.text;updateCount();currentId=id;$('id').value=id;state(row);}catch(error){say(error.message,error.message);}});
$('speak').addEventListener('click',async()=>{
 if(busy)return;const count=updateCount();if(count<20||count>3000){lengthMessage();return;}
 confirmed=false;currentId=token();$('id').value=currentId;const id=currentId,version=revision;
 $('preview').hidden=true;state({id,state:'running',text:normalizedText(),language:editor.dataset.language});polling(id);
 try{const row=await request(editor.dataset.generateUrl,params());if(version===revision)state(row);}
 catch(error){if(id===currentId){say(error.message,error.message);if(error.status>=400&&error.status<500){clearInterval(poll);poll=null;busy=false;$('text').readOnly=false;$('speak').disabled=false;if($('saved'))$('saved').disabled=false;editor.setAttribute('aria-busy','false');currentId='';$('id').value='';}/* Network errors poll the same operation, never repeat synthesis. */}}
});
$('player').addEventListener('ended',()=>{spoken=true;$('confirm').disabled=confirmed||!$('reviewed').checked;});
$('reviewed').addEventListener('change',()=>{$('confirm').disabled=confirmed||!spoken||!$('reviewed').checked;});
$('confirm').addEventListener('click',async()=>{if(!currentId||!spoken||!$('reviewed').checked)return;$('confirm').disabled=true;try{state(await request(editor.dataset.confirmBase.replace(zero,currentId),{...params(),reviewed:true}));}catch(error){say(error.message,error.message);$('confirm').disabled=false;}});
form.addEventListener('submit',event=>{if($('enabled').checked&&(textLength()<20||textLength()>3000)){event.preventDefault();event.stopImmediatePropagation();lengthMessage();editor.scrollIntoView({behavior:'smooth',block:'center'});return;}if($('enabled').checked&&!confirmed){event.preventDefault();event.stopImmediatePropagation();say('Сначала озвучьте текущий текст, прослушайте и подтвердите аудио.','Алдымен ағымдағы мәтінді дыбыстап, тыңдап, аудионы растаңыз.');editor.scrollIntoView({behavior:'smooth',block:'center'});}else if(!$('enabled').checked){$('text').disabled=true;$('id').disabled=true;}},true);
$('body').hidden=!$('enabled').checked;updateCount();
if(currentId){const id=currentId;request(editor.dataset.statusBase.replace(zero,id)).then(state).catch(()=>invalidated());}
})();
