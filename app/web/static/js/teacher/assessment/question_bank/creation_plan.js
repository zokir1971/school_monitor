(() => {
 function init(){document.querySelectorAll('[data-creation-plan]').forEach(root=>{
  if(root.dataset.ready)return;root.dataset.ready='1';
  const form=root.closest('form'),list=root.querySelector('[data-plan-rows]'),hidden=root.querySelector('[data-plan-value]'),total=root.querySelector('[data-plan-total]'),error=root.querySelector('[data-plan-error]'),rules=JSON.parse(root.dataset.rules),labels=JSON.parse(root.dataset.labels);
  const rows=()=>[...list.children],field=(row,key)=>row.querySelector('[data-plan-'+key+']');
  function rubricRows(row, n, active){
   const editor=field(row,'rubric');if(!editor)return [];
   editor.hidden=!active;
   const list=editor.querySelector('[data-rubric-rows]');
   const count=Number.isInteger(n)&&n>=1&&n<=50?n:0;
   while(active&&list.children.length<count){
    const index=list.children.length,seed=row._rubricSeed?.[index]||{};
    const part=document.createElement('div');part.className='qb-rubric-row';
    for(const [key,label,limit] of [['title',labels.criterion,200],['description',labels.descriptor,2000],['max_score',labels.criterion_score,100]]){
     const wrapper=document.createElement('label'),caption=document.createElement('span');
     caption.textContent=label+' '+(index+1);wrapper.append(caption);
     const input=document.createElement(key==='max_score'?'input':'textarea');
     input.dataset.rubricField=key;input.required=true;
     if(key==='max_score'){input.type='number';input.min='1';input.max='100';input.step='1';input.value=seed.max_score??row._rubricWeights?.[index]??2;}
     else{input.rows=2;input.maxLength=limit;input.value=seed[key]??'';}
     wrapper.append(input);part.append(wrapper);
    }
    list.append(part);
   }
   const result=[];
   [...list.children].forEach((part,index)=>{
    const enabled=active&&index<count;part.hidden=!enabled;
    const values={id:'C'+(index+1)};
    part.querySelectorAll('[data-rubric-field]').forEach(input=>{
     input.disabled=!enabled;input.setCustomValidity('');input.setAttribute('aria-invalid','false');
     if(!enabled)return;
     const key=input.dataset.rubricField;
     values[key]=key==='max_score'?Number(input.value):input.value.trim();
     const ok=key==='max_score'?Number.isInteger(values[key])&&values[key]>=1&&values[key]<=100:!!values[key]&&values[key].length<=(key==='title'?200:2000);
     if(!ok){input.setCustomValidity(labels.rubric_error);input.setAttribute('aria-invalid','true');}
    });
    if(enabled)result.push(values);
   });
   return result;
  }
  function refresh(){
   let cards=0,units=0,scoreTotal=0,valid=true;const messages=[];
   const plan=rows().map((row,index)=>{
    const kind=field(row,'type').value,rule=rules[kind],manual=kind==='manual_review';
    const count=Number(field(row,'count').value),n=Number(field(row,'elements').value),points=Number(field(row,'points').value),correct=Number(field(row,'correct').value);
    field(row,'elements').min=rule.min_elements;field(row,'elements').max=rule.max_elements;
    const detailed=manual&&root.dataset.ai==='1';
    const rubric=rubricRows(row,n,detailed);
    field(row,'criteria').closest('label').hidden=!manual||detailed;field(row,'correct').closest('label').hidden=kind!=='multiple_choice';field(row,'points').closest('label').hidden=manual;
    field(row,'criteria').disabled=!manual||detailed;
    const weights=detailed?rubric.map(c=>c.max_score):field(row,'criteria').value.split(',').map(v=>Number(v.trim()));
    const maximum=manual?weights.reduce((a,b)=>a+b,0):n*points;field(row,'score').value=Number.isFinite(maximum)?maximum:0;
    const elementLabel=labels.element_types?.[kind]||labels.elements;
    row.querySelector('[data-plan-elements-label]').textContent=elementLabel;
    const issues=[];
    function check(key,ok,requirement){const input=field(row,key);input.setCustomValidity?.(ok?'':requirement);input.setAttribute?.('aria-invalid',ok?'false':'true');if(!ok)issues.push(requirement);}
    check('count',Number.isInteger(count)&&count>=1&&count<=10,labels.cards+': 1–10');
    check('elements',Number.isInteger(n)&&n>=rule.min_elements&&n<=rule.max_elements,elementLabel+': '+rule.min_elements+'–'+rule.max_elements);
    check('points',manual||(Number.isInteger(points)&&points>=1&&points<=100),labels.points+': 1–100');
    check('criteria',!manual||(weights.length===n&&weights.every(v=>Number.isInteger(v)&&v>=1&&v<=100)),labels.criteria+': '+n+' × (1–100)');
    check('correct',kind!=='multiple_choice'||[2,3].includes(correct),labels.correct+': 2–3');
    if(detailed&&(rubric.length!==n||field(row,'rubric').querySelector('[aria-invalid="true"]')))issues.push(labels.rubric_error);
    if(issues.length){valid=false;messages.push(`${index+1}) ${field(row,'type').selectedOptions[0]?.textContent}: ${issues.join('; ')}`);}
    cards+=count;units+=count*n;scoreTotal+=count*maximum;
    field(row,'row-summary').textContent=`${index+1}) ${field(row,'type').selectedOptions[0]?.textContent} · ${field(row,'difficulty').selectedOptions[0]?.textContent}: ${manual?count+' × ('+weights.join('+')+')':count+' × '+n+' × '+points} · ${labels.total}: ${count*maximum}`;
    field(row,'remove').disabled=rows().length===1;
    const result={question_type:kind,difficulty:field(row,'difficulty').value,count,element_score_policy:'weighted_elements_v2',element_count:n,points_per_element:points,max_score:String(maximum)};
    if(manual)result.criterion_points=weights;
    if(detailed)result.teacher_criteria=rubric;
    if(kind==='multiple_choice'){result.option_count=4;result.correct_option_count=correct;}
    return result;
   });
   if(!Number.isFinite(cards)||cards<1||cards>10){valid=false;messages.push(labels.cards+' 1–10');}
   if(root.dataset.ai==='1'&&units>32){valid=false;messages.push(labels.budget);}
   hidden.value=JSON.stringify(plan);
   if(hidden.value.length>100000){valid=false;messages.push(labels.plan_size);}
   total.textContent=`${labels.cards}: ${cards} · ${labels.elements_total}: ${units} · ${labels.total}: ${scoreTotal}`;
   error.textContent=messages.join('\n');error.style.whiteSpace='pre-line';error.hidden=valid;root.querySelector('[data-plan-add]').disabled=cards>=10;
   return valid;
  }
  function add(value={}){
   const row=root.querySelector('template').content.firstElementChild.cloneNode(true);list.append(row);
   field(row,'type').value=value.question_type||'single_choice';field(row,'difficulty').value=value.difficulty||'basic';field(row,'count').value=value.count??1;
   const kind=field(row,'type').value,old=value.max_score?Number(value.max_score):1;
   field(row,'elements').value=value.element_count??(['short_text','multiple_choice','image_choice','manual_review'].includes(kind)?1:old);
   field(row,'points').value=value.points_per_element??(['short_text','multiple_choice','image_choice'].includes(kind)?old:1);
   field(row,'correct').value=value.correct_option_count??(kind==='multiple_choice'&&[2,3].includes(old)?old:2);
   field(row,'criteria').value=(value.criterion_points||[old]).join(',');
   row._rubricSeed=value.teacher_criteria||[];row._rubricWeights=value.criterion_points||[];
   if(kind==='manual_review')row._manualCount=field(row,'elements').value;
   field(row,'remove').addEventListener('click',()=>{if(rows().length>1)row.remove();refresh();});
   field(row,'elements').addEventListener('input',()=>{if(field(row,'type').value==='manual_review')row._manualCount=field(row,'elements').value;});
   field(row,'type').addEventListener('change',()=>{const manual=field(row,'type').value==='manual_review';const rule=rules[field(row,'type').value];field(row,'elements').value=manual&&root.dataset.ai==='1'?(row._manualCount??3):rule.min_elements;refresh();});
   refresh();
  }
  let initial;try{initial=JSON.parse(hidden.value);}catch{};(Array.isArray(initial)&&initial.length?initial:[{}]).forEach(add);
  root.addEventListener('input',refresh);root.addEventListener('change',refresh);root.querySelector('[data-plan-add]').addEventListener('click',()=>{if(rows().length<10)add();});
  form.addEventListener('submit',event=>{if(!refresh()){event.preventDefault();event.stopImmediatePropagation();error.scrollIntoView({block:'center'});}},true);
 });}
 if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init);else init();
})();
