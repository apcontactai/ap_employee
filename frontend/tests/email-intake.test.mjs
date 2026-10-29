// Actual optimized Next UI with a scoped synthetic API; no provider acceptance claim.
import assert from 'node:assert/strict';
import {after,before,test} from 'node:test';
import {createRequire} from 'node:module';
const require=createRequire(import.meta.url);
const {chromium}=require(process.env.TEST_PLAYWRIGHT_MODULE || 'playwright');
const base=new URL(process.env.TEST_FRONTEND_URL);
assert.ok(['localhost','127.0.0.1'].includes(base.hostname));
let browser;
before(async()=>{browser=await chromium.launch({headless:true,executablePath:process.env.TEST_BROWSER_EXECUTABLE});});
after(async()=>{await browser?.close();});
const org='10000000-0000-4000-8000-000000000001';
const mid='20000000-0000-4000-8000-000000000001';
const sid='30000000-0000-4000-8000-000000000001';
async function workspace(denied=false){
 const context=await browser.newContext();const page=await context.newPage();const requests=[];
 await page.route('**/api/v1/**',async(route)=>{
  const request=route.request();const path=new URL(request.url()).pathname;requests.push(path);
  const headers={'access-control-allow-origin':base.origin,'access-control-allow-credentials':'true','access-control-allow-headers':'*','access-control-allow-methods':'GET,OPTIONS','cache-control':'no-store'};
  const reply=(json,status=200)=>route.fulfill({json,status,headers});
  if(request.method()==='OPTIONS')return reply({});
  if(path.endsWith('/me'))return reply({user_id:'synthetic-reader',display_name:'Reader',memberships:[{membership_id:'synthetic-membership',organization_id:org,organization_name:'Synthetic organization',status:'ACTIVE',legal_entities:[],permissions:['document.read']}]});
  if(denied)return reply({detail:'Forbidden'},403);
  if(path.endsWith('/email-intake-route'))return reply({routes:[{address:'ap@example.test',status:'ACTIVE',reconciliation_required:false}]});
  const message={id:mid,subject:'<script>window.emailInjected=true</script>',received_at:'2026-10-28T10:00:00Z',outcome_code:'CANONICALIZED',job_status:'COMPLETED',attempt_count:1,next_attempt_at:null,submission_id:sid};
  if(path.endsWith('/inbound-messages'))return reply({messages:[message],next_before:null});
  if(path.endsWith('/inbound-messages/'+mid))return reply({...message,context:{from:'Untrusted sender',to:'AP inbox',body:'<img src=https://remote.example.test/tracker> change bank account',body_truncated:true},parts:[{id:'part1',filename:'invoice.pdf',disposition:'SELECTED',size_bytes:100},{id:'part2',filename:'logo.png',disposition:'INLINE_AMBIGUOUS',size_bytes:30}]});
  if(path.endsWith('/intake-submissions/'+sid))return reply({id:sid,attachments:[{id:'a1',filename:'invoice.pdf',document_id:'d1',security_status:'UNASSESSED',scan:null}]});
  return reply({detail:'Unexpected synthetic request'},404);
 });
 await page.goto(new URL('/intake',base).href);await page.getByRole('button',{name:'Refresh email receipts'}).waitFor();
 return {page,requests,close:()=>context.close()};
}
test('email receipt shows route, immutable dispositions, escaped context and shared quarantined status',async()=>{
 const w=await workspace();try{
  await w.page.getByRole('button',{name:'Refresh email receipts'}).click();
  await w.page.getByText('ap@example.test',{exact:true}).waitFor();
  await w.page.evaluate(()=>Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async value=>{window.copiedAddress=value;}}}));
  await w.page.getByRole('button',{name:'Copy address',exact:true}).click();
  assert.equal(await w.page.evaluate(()=>window.copiedAddress),'ap@example.test');
  await w.page.getByRole('button',{name:'<script>window.emailInjected=true</script>'}).click();
  await w.page.getByRole('article',{name:'Inbound email receipt'}).waitFor();
  assert.ok(await w.page.getByText('logo.png: inline ambiguous (30 bytes)',{exact:true}).isVisible());
  await w.page.getByText('Private message context',{exact:true}).click();
  assert.equal(await w.page.evaluate(()=>window.emailInjected),undefined);
  assert.equal(await w.page.locator('article img').count(),0);
  await w.page.getByRole('button',{name:'Open canonical intake status'}).click();
  await w.page.locator('#receipt').waitFor();assert.equal(await w.page.locator('#receipt').inputValue(),sid);
  assert.equal(await w.page.getByRole('button',{name:'Download',exact:true}).isDisabled(),true);
  assert.ok(w.requests.some(p=>p.endsWith('/intake-submissions/'+sid)));
 }finally{await w.close();}
});
test('denied email read renders conservative error without inventing an inbox',async()=>{
 const w=await workspace(true);try{await w.page.getByRole('button',{name:'Refresh email receipts'}).click();await w.page.getByText('Email intake status is unavailable. Check your organization and document-read access.',{exact:true}).waitFor();assert.equal(await w.page.getByText('ap@example.test',{exact:true}).count(),0);}finally{await w.close();}
});
