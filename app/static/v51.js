'use strict';
// Inventory V5.1 - extra UI, shares api(), items, user, rowsTable() from base script.
let v51Teams=[],v51Members=[],v51Suppliers=[];
const isAdmin=()=>['Developer','Admin'].includes(user?.role);
function v51Options(rows,empty='Pilih'){return `<option value="">${esc(empty)}</option>`+rows.map(x=>`<option value="${x.id}">${esc(x.name)}</option>`).join('')}
async function loadV51Teams(){if(!token)return;try{
  const prev=$('movement_team').value,prevSupplier=$('movement_responsible').value;
  [v51Teams,v51Members,v51Suppliers]=await Promise.all([api('/teams'),api('/team-members'),api('/suppliers')]);
  $('movement_team').innerHTML=v51Options(v51Teams,'Tanpa Divisi');$('movement_team').value=prev;
  $('movement_responsible').innerHTML=v51Options(v51Suppliers,'Tidak dipilih');
  $('movement_responsible').value=prevSupplier;
  if(isAdmin()){let selected=$('member_team').value;$('member_team').innerHTML=v51Options(v51Teams);$('member_team').value=selected||v51Teams[0]?.id||'';}
  updateV51MemberChoices();
}catch(e){notice(e.message,true)}}
function updateV51MemberChoices(){let eligible=v51Members.filter(x=>x.team_id===$('movement_team').value*1);
  let old=$('movement_receiver').value;$('movement_receiver').innerHTML=v51Options(eligible,'Tidak dipilih');$('movement_receiver').value=old;
}
$('movement_team').onchange=updateV51MemberChoices;
async function loadMemberTable(){try{let rows=await api('/team-members?include_inactive=true');rows=rows.filter(x=>x.team_id===$('member_team').value*1);
 $('member_table').innerHTML=rowsTable(['Nama','Status','Aksi'],rows.map(x=>[x.name,x.active?'Aktif':'Nonaktif','']));
 $('member_table').querySelectorAll('tbody tr').forEach((tr,i)=>{let x=rows[i],cell=tr.lastElementChild;
  for(let action of ['Ubah',x.active?'Nonaktifkan':'Aktifkan']){let btn=document.createElement('button');btn.className='secondary';btn.textContent=action;btn.onclick=async()=>{
    try{let body;if(action==='Ubah'){let name=prompt('Nama anggota:',x.name);if(!name||!name.trim())return;body={name:name.trim()}}else{if(!confirm('Ubah status '+x.name+'?'))return;body={active:!x.active}}
      await api('/team-members/'+x.id,{method:'PATCH',body:JSON.stringify(body)});await loadMemberTable();await loadV51Teams();notice('Anggota diperbarui');
    }catch(e){notice(e.message,true)}
  };cell.appendChild(btn)}
 });
}catch(e){notice(e.message,true)}}
$('member_team').onchange=loadMemberTable;
$('member_load').onclick=async()=>{await loadV51Teams();await loadMemberTable()};
$('member_add').onclick=async()=>{try{let team_id=Number($('member_team').value),name=$('member_name').value.trim();if(!team_id||!name)throw Error('Pilih divisi dan nama anggota');await api('/team-members',{method:'POST',body:JSON.stringify({team_id,name})});$('member_name').value='';await loadMemberTable();await loadV51Teams();notice('Anggota ditambahkan')}catch(e){notice(e.message,true)}};
async function loadApprovals(){try{let rows=await api('/outgoing-requests?status=pending');
 $('approval_table').innerHTML=rowsTable(['ID','Barang','Jumlah','Divisi','Supplier / Penanggung Jawab','Penerima','Pemohon','Status','Aksi'],rows.map(x=>[x.id,x.code+' — '+x.item_name,x.qty_input+' '+x.unit,x.team_name,x.responsible_name,x.receiver_name,x.requested_by_name,x.status,'']));
 $('approval_table').querySelectorAll('tbody tr').forEach((tr,i)=>{let x=rows[i],cell=tr.lastElementChild;if(!isAdmin()){cell.textContent='Menunggu Admin';return}
  for(let approve of [true,false]){let btn=document.createElement('button');btn.textContent=approve?'Setujui':'Tolak';btn.className=approve?'':'danger';btn.onclick=async()=>{if(!confirm((approve?'Setujui':'Tolak')+' permintaan #'+x.id+'?'))return;let note=prompt('Catatan keputusan (opsional):','');if(note===null)return;try{await api('/outgoing-requests/'+x.id+'/decision',{method:'POST',body:JSON.stringify({approve,note})});notice('Keputusan disimpan');await Promise.all([loadApprovals(),loadItems(),loadHistory(),loadSummary()])}catch(e){notice(e.message,true)}};cell.appendChild(btn)}
 });
}catch(e){notice(e.message,true)}}
$('approval_reload').onclick=loadApprovals;
async function loadAlerts(){try{let rows=await api('/stock-alerts');$('alerts_table').innerHTML=rowsTable(['Barang','Stok','Minimum','Kekurangan'],rows.map(x=>[x.code+' — '+x.name,x.stock_base+' '+x.base_unit,x.min_stock_base+' '+x.base_unit,Math.max(0,x.deficit)+' '+x.base_unit]));$('policy_item').innerHTML=v51Options(items.map(x=>({...x,name:x.code+' — '+x.name})))}catch(e){notice(e.message,true)}}
$('alerts_reload').onclick=loadAlerts;
$('policy_item').onchange=()=>{let x=items.find(x=>x.id==$('policy_item').value);if(x){$('policy_min').value=x.min_stock_base??0;$('policy_approval').value=x.approval_threshold_base??''}};
$('policy_save').onclick=async()=>{let id=Number($('policy_item').value),min_stock_base=Number($('policy_min').value),approval_threshold_base=$('policy_approval').value?Number($('policy_approval').value):null;if(!id||!Number.isSafeInteger(min_stock_base)||min_stock_base<0){notice('Data stok minimum belum valid',true);return}try{await api('/items/'+id+'/policy',{method:'PATCH',body:JSON.stringify({min_stock_base,approval_threshold_base})});notice('Aturan tersimpan');await loadItems();await loadAlerts()}catch(e){notice(e.message,true)}};
async function loadStocktakeLines(){let id=Number($('stocktake_session').value);if(!id){$('stocktake_lines').textContent='Belum ada sesi';return}try{let rows=await api('/stocktakes/'+id+'/lines');$('stocktake_lines').innerHTML=rowsTable(['Barang','Stok Awal','Hitung Fisik','Selisih','Satuan'],rows.map(x=>[x.code+' — '+x.name,x.snapshot_base,x.counted_base,x.counted_base-x.snapshot_base,x.base_unit]))}catch(e){notice(e.message,true)}}
async function loadStocktakes(){try{let rows=await api('/stocktakes'),old=$('stocktake_session').value;$('stocktake_session').innerHTML=v51Options(rows.map(x=>({...x,name:'#'+x.id+' '+x.name+' ('+x.status+')'})));$('stocktake_session').value=old||rows[0]?.id||'';$('stocktake_item').innerHTML=v51Options(items.map(x=>({...x,name:x.code+' — '+x.name+' ('+x.base_unit+')'})));await loadStocktakeLines()}catch(e){notice(e.message,true)}}
$('stocktake_session').onchange=loadStocktakeLines;
$('stocktake_reload').onclick=loadStocktakes;
$('stocktake_create').onclick=async()=>{let name=$('stocktake_name').value.trim();if(!name){notice('Isi nama sesi',true);return}try{let r=await api('/stocktakes',{method:'POST',body:JSON.stringify({name})});$('stocktake_name').value='';await loadStocktakes();$('stocktake_session').value=r.id;await loadStocktakeLines();notice('Sesi dibuat')}catch(e){notice(e.message,true)}};
$('stocktake_line').onclick=async()=>{let session=Number($('stocktake_session').value),item_id=Number($('stocktake_item').value),counted_base=Number($('stocktake_count').value);if(!session||!item_id||!Number.isSafeInteger(counted_base)||counted_base<0){notice('Pilih barang dan jumlah valid',true);return}try{await api('/stocktakes/'+session+'/lines',{method:'PUT',body:JSON.stringify({item_id,counted_base})});notice('Hasil hitung disimpan');await loadStocktakeLines()}catch(e){notice(e.message,true)}};
$('stocktake_post').onclick=async()=>{let id=Number($('stocktake_session').value);if(!id||!confirm('FINAL: posting selisih ke stok? Tindakan ini tercatat permanen.'))return;try{await api('/stocktakes/'+id+'/post',{method:'POST'});notice('Stock opname diposting');await Promise.all([loadStocktakes(),loadItems(),loadAlerts(),loadSummary()])}catch(e){notice(e.message,true)}};
for(let [id,ext] of [['exportxlsx','xlsx'],['exportpdf','pdf']])$(id).onclick=async()=>{try{await downloadAuthorized('/api/reports/movements.'+ext+'?date_from='+encodeURIComponent($('report_from').value)+'&date_to='+encodeURIComponent($('report_to').value),'Laporan_Inventory_V51.'+ext)}catch(e){notice(e.message,true)}};
document.querySelectorAll('#tabs button').forEach(b=>b.addEventListener('click',async()=>{if(!token)return;switch(b.dataset.tab){case 'movement':await loadV51Teams();break;case 'members':await loadV51Teams();await loadMemberTable();break;case 'approvals':await loadApprovals();break;case 'stockalerts':await loadAlerts();break;case 'stocktake':await loadStocktakes();break;}}));
