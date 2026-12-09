(() => {
  'use strict';
  const find=(node,selector)=>node.querySelector(selector);
  const escape=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
  const dateText=d=>d.replace(/^(\d{4})-(\d{2})-(\d{2})$/,(_,y,m,n)=>Number(m)+'月'+Number(n)+'日');
  const imgUrl=(ctx,id)=>'/api/meal-photos/'+Number(id)+'?mode='+encodeURIComponent(ctx.mode);
  const options=(method,body)=>({method,...(body?{body:JSON.stringify(body)}:{})});
  function archiveUrl(ctx,day){
    const q=new URLSearchParams({mode:ctx.mode});
    if(day){q.set('from',day);q.set('to',day)}
    return '/api/meal-photos/archive?'+q.toString();
  }
  async function photoBlob(file){
    if(!['image/jpeg','image/png','image/webp','image/avif','image/heic','image/heif'].includes(file.type)&&!/\.(jpe?g|png|webp|avif|heic|heif)$/i.test(file.name)){
      throw Error('请选择常见格式的饮食照片。');
    }
    if(file.size>32*1024*1024)throw Error('单张原图请控制在三十二兆字节以内。');
    let bitmap;
    try{bitmap=await createImageBitmap(file,{imageOrientation:'from-image'})}
    catch{throw Error('浏览器无法打开这张照片，可先将其转换为常见图片格式。')}
    try{
      const canvas=document.createElement('canvas'),scale=Math.min(1,1920/Math.max(bitmap.width,bitmap.height));
      canvas.width=Math.max(1,Math.round(bitmap.width*scale));
      canvas.height=Math.max(1,Math.round(bitmap.height*scale));
      const graphics=canvas.getContext('2d');
      graphics.fillStyle='#fff';
      graphics.fillRect(0,0,canvas.width,canvas.height);
      graphics.drawImage(bitmap,0,0,canvas.width,canvas.height);
      const image=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',.88));
      if(!image)throw Error('照片暂时无法处理，请重新选择。');
      return image;
    }finally{bitmap.close()}
  }
  async function upload(ctx,date,blob){
    let res;
    try{
      res=await fetch('/api/meal-photos?'+new URLSearchParams({mode:ctx.mode,date}),{
        method:'POST',headers:{'Content-Type':blob.type},body:blob
      });
    }catch{throw Error('无法连接本地服务，照片尚未保存。')}
    if(!res.ok){
      const info=await res.json().catch(()=>({}));
      throw Error(info.error||'照片保存失败，请重试。');
    }
  }
  function recognizer(host,ctx,modal,consume){
    let images=[],chosen=0,request=null,revision=0;
    host.hidden=true;
    host.innerHTML='<div data-vision-tools></div><div data-vision-permission></div><p class="fx-note" data-vision-status role="status"></p>';
    const tools=find(host,'[data-vision-tools]'),permission=find(host,'[data-vision-permission]');
    const status=find(host,'[data-vision-status]');
    function invalidate(){
      revision++;
      request?.abort();request=null;
      permission.replaceChildren();status.textContent='';
    }
    function show(list){
      invalidate();images=list;chosen=0;host.hidden=!images.length;
      tools.innerHTML=(images.length>1?'<label class="fx-field"><span>选择要识别的照片</span><select data-vision-image>'+
        images.map((_,i)=>'<option value="'+i+'">第 '+(i+1)+' 张</option>').join('')+'</select></label>':'')+
        '<button type="button" class="fx-btn fx-secondary" data-vision-start>'+window.btIcon('spark',17)+'识别菜品和食材比例</button>';
      const picker=find(tools,'select');
      if(picker)picker.onchange=()=>{invalidate();chosen=Number(picker.value)};
      find(tools,'[data-vision-start]').onclick=preview;
    }
    async function preview(){
      invalidate();
      const version=revision, photo=images[chosen];
      if(!photo)return;
      status.textContent='正在读取识别服务设置…';
      try{
        const provider=await ctx.api('food-vision');
        if(!host.isConnected||version!==revision)return;
        if(!provider.configured){
          status.textContent='请在「我的 → 模型服务」填写支持图像的模型名称。你仍可手动填写菜品和分量。';
          return;
        }
        status.textContent='';
        permission.innerHTML='<div class="meal-photo-consent"><b>发送第 '+(chosen+1)+' 张照片用于识别？</b><p>服务地址 '+escape(provider.baseUrl)+'<br>图像模型 '+escape(provider.model)+'</p>'+
          '<p>本次只发送这张经压缩的照片。服务可能计费。识别结果会加入草稿，核对后再保存。</p><div>'+
          '<button type="button" class="fx-btn fx-primary" data-vision-confirm>确认发送这张照片</button><button type="button" class="fx-btn fx-secondary" data-vision-cancel>取消</button></div></div>';
        find(permission,'[data-vision-cancel]').onclick=invalidate;
        find(permission,'[data-vision-confirm]').onclick=()=>recognize(provider,photo,version);
      }catch(error){if(version===revision)status.textContent=error.message}
    }
    async function recognize(provider,photo,version){
      if(version!==revision||request)return;
      const abort=new AbortController();
      request=abort;permission.replaceChildren();status.textContent='正在识别菜品、分量和食材比例…';
      try{
        const response=await fetch('/api/food-vision?'+new URLSearchParams({mode:ctx.mode}),{
          method:'POST',body:photo,signal:abort.signal,
          headers:{'Content-Type':photo.type,'X-Photo-Consent':'yes','X-Photo-Token':provider.previewToken}
        });
        const result=await response.json();
        if(!host.isConnected||version!==revision)return;
        if(!response.ok)throw Error(result.error||'识别暂时失败，请重试。');
        if(result.dishes?.length)consume(result.dishes);
        status.textContent=result.dishes?.length
          ? '已加入草稿。请核对分量、食材比例和营养参考值，再保存餐食。'
          : (result.message||'没有识别出可确认的菜品，可以手动填写。');
      }catch(error){
        if(host.isConnected&&version===revision&&error.name!=='AbortError'){
          status.textContent=error.message||'识别暂时失败，可手动继续记餐。';
        }
      }finally{if(request===abort)request=null}
    }
    modal.dialog.addEventListener('close',invalidate,{once:true});
    return {show, busy:()=>Boolean(request)};
  }
  function attach(host,ctx,modal,expanded=false,onRecognized=null){
    let consent=ctx.state.mealPhotoConsent??null;
    let urls=[],blobs=[],pending=null,choicePending=null;
    host.innerHTML='<details class="fx-details meal-photo-picker"'+(expanded?' open':'')+'><summary>添加照片</summary>'+
      '<p class="fx-note">可对照照片填写菜名。在本机保存的照片会按记录日期归档。</p>'+
      '<label class="fx-file">'+window.btIcon('camera',17)+'选择照片<input type="file" data-photo accept="image/*" multiple aria-label="选择饮食照片"></label>'+
      '<div class="meal-photo-preview" data-photo-preview></div><div class="meal-vision" data-meal-vision hidden></div><div data-photo-choice></div><p class="fx-note" data-photo-status aria-live="polite"></p></details>';
    const input=find(host,'[data-photo]'),choice=find(host,'[data-photo-choice]'),previews=find(host,'[data-photo-preview]'),status=find(host,'[data-photo-status]');
    const vision=onRecognized?recognizer(find(host,'[data-meal-vision]'),ctx,modal,onRecognized):null;
    function setChoice(){
      if(!blobs.length&&consent===null){choice.innerHTML='';return}
      if(consent===null){
        choice.innerHTML='<div class="meal-photo-consent"><b>允许步时把饮食照片保存在本机吗？</b><p>照片按天归档，你可以从相册下载或删除。</p><div><button type="button" class="fx-btn fx-primary" data-photo-allow>允许保存</button><button type="button" class="fx-btn fx-secondary" data-photo-preview-only>仅预览</button></div></div>';
      }else{
        choice.innerHTML='<p class="fx-note">'+(consent?'选中的照片会在保存时归档。':'当前仅在这个窗口预览。')+'</p><button type="button" class="photo-text" '+(consent?'data-photo-preview-only':'data-photo-allow')+'>'+(consent?'改为仅预览':'允许本机保存')+'</button>';
      }
      choice.onclick=async e=>{
        const button=e.target.closest('button');
        if(!button||choicePending)return;
        const allowed=button.hasAttribute('data-photo-allow');
        choice.querySelectorAll('button').forEach(b=>b.disabled=true);
        modal.error('');
        choicePending=ctx.api('meal-photos/consent',options('PUT',{allowed}));
        try{await choicePending;consent=allowed;ctx.state.mealPhotoConsent=allowed}
        catch(error){modal.error(error.message)}
        finally{choicePending=null;setChoice()}
      };
    }
    setChoice();
    input.onchange=()=>{
      const files=Array.from(input.files||[]);
      if(!files.length)return;
      if(files.length>8){modal.error('每次最多选择八张照片。');input.value='';return}
      input.disabled=true;modal.error('');status.textContent='正在准备照片…';
      pending=Promise.all(files.map(photoBlob));
      pending.then(images=>{
        if(!host.isConnected)return;
        urls.forEach(url=>URL.revokeObjectURL(url));
        blobs=images;urls=images.map(image=>URL.createObjectURL(image));modal.urls.push(...urls);
        previews.innerHTML=urls.map((url,i)=>'<img src="'+url+'" alt="待保存的饮食照片 '+(i+1)+'">').join('');
        status.textContent='已选择 '+images.length+' 张照片。';setChoice();vision?.show(images);
      }).catch(error=>{modal.error(error.message);status.textContent='本次选择未更新。'})
        .finally(()=>{input.disabled=false;pending=null});
    };
    return {
      async ready(){
        if(pending)await pending;
        if(choicePending)await choicePending;
        if(vision?.busy())throw Error('菜品正在识别，完成后可核对并保存。');
        if(blobs.length&&consent===null)throw Error('请为照片选择「允许保存」或「仅预览」。');
      },
      async save(date){
        if(consent!==true)return 0;
        for(const image of blobs)await upload(ctx,date,image);
        return blobs.length;
      }
    };
  }
  function open(ctx,date){
    const day=/^\d{4}-\d{2}-\d{2}$/.test(date||'')?date:ctx.state.today;
    const photos=ctx.state.mealPhotos.filter(image=>image.date===day);
    const ui=window.ByTimeFeatures.layer(dateText(day)+'饮食相册','饮食日记',
      '<div class="meal-photo-gallery">'+(photos.length?photos.map((photo,i)=>{
        const url=imgUrl(ctx,photo.id);
        return '<figure><a href="'+escape(url)+'" target="_blank" rel="noopener" aria-label="查看原尺寸照片 '+(i+1)+'"><img src="'+escape(url)+'" alt="饮食照片 '+(i+1)+'"></a>'+
          '<figcaption><button data-remove-photo="'+photo.id+'" class="photo-text" type="button">删除照片</button></figcaption></figure>';
      }).join(''):'<p class="fx-note">这天还没有保存的饮食照片。</p>')+'</div><div data-daily-photo-picker></div>'+
      '<div class="meal-photo-tools"><a class="fx-btn fx-secondary" href="'+escape(archiveUrl(ctx,day))+'" download>下载当日饮食</a>'+
      '<button class="fx-btn fx-primary" type="button" data-save-photos>保存所选照片</button></div>');
    const attachment=attach(find(ui.body,'[data-daily-photo-picker]'),ctx,ui,true);
    const save=find(ui.body,'[data-save-photos]');
    save.onclick=async()=>{
      save.disabled=true;ui.error('');
      try{
        await attachment.ready();
        const count=await attachment.save(day);
        if(!count){ui.error('请先选择照片并允许本机保存。');return}
        ui.finish();await ctx.refresh();ctx.toast?.('照片已归档到 '+dateText(day));
      }catch(error){ui.error(error.message);if(!ui.dialog.isConnected)ctx.toast?.('请重新打开相册查看照片。')}
      finally{save.disabled=false}
    };
    find(ui.body,'.meal-photo-gallery').onclick=e=>{
      const remove=e.target.closest('[data-remove-photo]');
      if(!remove)return;
      const id=Number(remove.dataset.removePhoto);
      const confirm=window.ByTimeFeatures.layer('删除这张照片','饮食相册',
        '<p class="fx-copy">这张照片会从当天的相册和后续下载中移除。</p><div class="fx-form-foot">'+
        '<button type="button" class="fx-btn fx-secondary" data-keep-photo>保留照片</button>'+
        '<button type="button" class="fx-btn fx-danger" data-confirm-photo>删除照片</button></div>');
      find(confirm.body,'[data-keep-photo]').onclick=confirm.finish;
      const btn=find(confirm.body,'[data-confirm-photo]');
      btn.onclick=async()=>{
        btn.disabled=true;
        try{await ctx.api('meal-photos/'+id,options('DELETE'));confirm.finish();await ctx.refresh();ctx.toast?.('照片已删除')}
        catch(error){confirm.error(error.message);btn.disabled=false}
      };
    };
  }
  window.ByTimeMealPhotos=Object.freeze({attach,open,archiveUrl});
})();
