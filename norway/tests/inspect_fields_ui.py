"""Fields layout and real editor interactions through the shared Edge inspector."""
import importlib.util
from pathlib import Path


path=Path(__file__).resolve().parents[3]/'.tools/inspect_streamlit.py'
spec=importlib.util.spec_from_file_location('shared_streamlit_inspector',path)
inspector=importlib.util.module_from_spec(spec)
spec.loader.exec_module(inspector)
shared_capture=inspector.Browser.capture
shared_readiness=inspector.readiness


def readiness(texts,selectors):
    return "(()=>{if(!document.documentElement)return {ready:false,errors:[]};return "+shared_readiness(texts,selectors)+";})()"


def fields_contract(extra='true'):
    # The first alphabetical field can legitimately be inspect-only. Require
    # the editor only after selecting the known executable Duva case below.
    return "(()=>{const r="+readiness(['Recommendation evidence'],['.st-key-field_history .js-plotly-plot .main-svg path'])+";r.fields={selector:document.querySelector('[data-testid=stSelectbox]')?.innerText,inputs:Array.from(document.querySelectorAll('.st-key-field_adjustment_editor input')).map(e=>({type:e.type,value:e.value}))};r.ready=r.ready && ("+extra+");return r;})()"


def checks(self):
    return self.evaluate("""(()=>{const bounds=e=>{if(!e)return null;const r=e.getBoundingClientRect();
      return {top:r.top,bottom:r.bottom,left:r.left,right:r.right,width:r.width,height:r.height};};
      const chart=document.querySelector('.st-key-field_history .js-plotly-plot');
      return {chart:bounds(chart),editor:bounds(document.querySelector('.st-key-field_adjustment_editor')),
        meta:chart?.layout.meta,series:chart?.data.map(t=>({name:t.name,x:t.x,y:t.y,line:t.line})),
        selector:document.querySelector('[data-testid=stSelectbox]')?.innerText,
        text:document.querySelector('[data-testid=stMain]')?.innerText,
        viewport:window.innerWidth,scrollWidth:document.documentElement.scrollWidth,
        controls:Array.from(document.querySelectorAll('.st-key-field_adjustment_editor input,.st-key-field_adjustment_editor button')).map(e=>({label:e.getAttribute('aria-label')||e.innerText,...bounds(e)}))};})()""")


def enter_change(self,value):
    point=self.evaluate("(()=>{const r=document.querySelector('.st-key-field_adjustment_editor [data-testid=stNumberInput] input').getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2};})()")
    for kind in ('mousePressed','mouseReleased'):
        self.call('Input.dispatchMouseEvent',{'type':kind,**point,'button':'left','clickCount':1})
    self.call('Input.dispatchKeyEvent',{'type':'keyDown','key':'a','code':'KeyA','modifiers':2,'windowsVirtualKeyCode':65})
    self.call('Input.dispatchKeyEvent',{'type':'keyUp','key':'a','code':'KeyA','modifiers':2,'windowsVirtualKeyCode':65})
    self.call('Input.insertText',{'text':str(value)})
    self.call('Input.dispatchKeyEvent',{'type':'keyDown','key':'Tab','code':'Tab','windowsVirtualKeyCode':9})
    self.call('Input.dispatchKeyEvent',{'type':'keyUp','key':'Tab','code':'Tab','windowsVirtualKeyCode':9})


def capture(self,path,contract,timeout):
    # Settle the actual Production entrypoint before navigation; all subsequent
    # screenshots use the same shared document/security/readiness fences.
    landing=shared_capture(self,path.with_stem(path.stem+'-production'),contract,timeout)
    self.evaluate("Array.from(document.querySelectorAll('a')).find(e=>e.textContent.trim()==='Fields').click()")
    initial=shared_capture(self,path.with_stem(path.stem+'-initial-field'),fields_contract(),timeout)
    point=self.evaluate("(()=>{const r=document.querySelector('[data-testid=stSelectbox] [role=combobox]').getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2};})()")
    for kind in ('mousePressed','mouseReleased'):
        self.call('Input.dispatchMouseEvent',{'type':kind,**point,'button':'left','clickCount':1})
    self.call('Input.insertText',{'text':'Duva'})
    self.evaluate("""new Promise((resolve,reject)=>{const end=Date.now()+5000;const pick=()=>{
      const option=Array.from(document.querySelectorAll('[role=option]')).find(e=>e.textContent.trim().toLowerCase()==='duva');
      if(option){option.click();resolve(true);}else if(Date.now()>end)reject(Error('Duva option missing'));else setTimeout(pick,100);};pick();})""")
    duva="document.querySelector('[data-testid=stSelectbox] input')?.value.toLowerCase()==='duva' && !!document.querySelector('.st-key-field_adjustment_editor [data-testid=stNumberInput] input')"
    result=shared_capture(self,path,fields_contract(duva),timeout)
    result['fields_checks']=checks(self)
    automatic=result['fields_checks']['meta']['suggested_forecast_mcm_d']
    baseline=result['fields_checks']['meta']['workbook_forecast_mcm_d']
    displayed=self.evaluate("document.querySelector('.st-key-field_adjustment_editor [data-testid=stNumberInput] input').value")
    if float(displayed)!=float(format(automatic-baseline,'.3g')):
        raise AssertionError('Automatic signed input does not display three significant figures')
    # Focusing and blurring a compact automatic value must not recommit its
    # rounded display text. Only actual typing is an analyst edit.
    self.evaluate("document.querySelector('.st-key-field_adjustment_editor [data-testid=stNumberInput] input').focus()")
    for kind in ('keyDown','keyUp'):
        self.call('Input.dispatchKeyEvent',{'type':kind,'key':'Tab','code':'Tab','windowsVirtualKeyCode':9})
    shared_capture(self,path.with_stem(path.stem+'-automatic-preview'),fields_contract(duva),timeout)
    self.evaluate("Array.from(document.querySelectorAll('.st-key-field_adjustment_editor button')).find(e=>e.textContent==='Apply field change').click()")
    applied=shared_capture(self,path.with_stem(path.stem+'-automatic-applied'),fields_contract("Array.from(document.querySelectorAll('[data-testid=stCaptionContainer]')).some(e=>e.textContent.startsWith('Applied '))"),timeout)
    applied['fields_checks']=checks(self)
    if applied['fields_checks']['meta']['selected_forecast_mcm_d']!=automatic:
        raise AssertionError('Untouched automatic Apply lost full calculation precision')
    result['automatic_precision']={'displayed':displayed,'expected_forecast':automatic,'applied':applied}
    result['interactions']=[]
    for value,label in ((.123456789,'positive'),):
        enter_change(self,value)
        preview=shared_capture(self,path.with_stem(path.stem+'-'+label+'-preview'),fields_contract("Array.from(document.querySelectorAll('[data-testid=stCaptionContainer]')).some(e=>e.textContent.includes('Preview'))"),timeout)
        preview['fields_checks']=checks(self)
        self.evaluate("Array.from(document.querySelectorAll('.st-key-field_adjustment_editor button')).find(e=>e.textContent==='Apply field change').click()")
        applied=shared_capture(self,path.with_stem(path.stem+'-'+label),fields_contract("Array.from(document.querySelectorAll('[data-testid=stCaptionContainer]')).some(e=>e.textContent.startsWith('Applied '))"),timeout)
        applied['fields_checks']=checks(self)
        result['interactions'].append({'change':value,'preview':preview,'applied':applied})
        if abs(applied['fields_checks']['meta']['selected_forecast_mcm_d']-applied['fields_checks']['meta']['workbook_forecast_mcm_d']-value)>1e-10:
            raise AssertionError('Rendered field forecast differs from signed input')
        if self.evaluate("Number(document.querySelector('.st-key-field_adjustment_editor [data-testid=stNumberInput] input').value)")!=value:
            raise AssertionError('Applied editor did not preserve the entered signed value')
        # Keep the main input and chart visible after narrow-layout button scroll.
        self.evaluate("document.querySelector('[data-testid=stMain]').scrollTo(0,0)")
    self.evaluate("Array.from(document.querySelectorAll('button')).find(e=>e.textContent.trim().startsWith('Maintenance notes')).click()")
    # This accepted replay has its schedule loaded but retains unquantified gas
    # risks. Retry must keep its existing missing-data condition, not be forced
    # into the UI merely to satisfy browser inspection.
    notes_contract="(()=>{const r="+readiness([],['[data-testid=stPopoverBody]'])+";r.notes=document.querySelector('[data-testid=stPopoverBody]')?.innerText;r.ready=r.ready && r.notes?.includes('gas-production impact not fully quantified');return r;})()"
    result['maintenance_notes']=shared_capture(self,path.with_stem(path.stem+'-maintenance-notes'),notes_contract,timeout)
    for kind in ('keyDown','keyUp'):
        self.call('Input.dispatchKeyEvent',{'type':kind,'key':'Escape','code':'Escape','windowsVirtualKeyCode':27})
    self.evaluate("Array.from(document.querySelectorAll('summary')).find(e=>e.textContent.includes('Evidence & technical details')).click()")
    self.evaluate("Array.from(document.querySelectorAll('summary')).find(e=>e.textContent.includes('Evidence & technical details')).scrollIntoView({block:'start'})")
    details="(()=>{const r="+readiness([],['.js-plotly-plot .main-svg path'])+";const d=Array.from(document.querySelectorAll('summary')).find(e=>e.textContent.includes('Evidence & technical details'))?.closest('details');r.ready=r.ready && !!d?.open && !!d.querySelector('.js-plotly-plot .main-svg path');return r;})()"
    result['technical_details']=shared_capture(self,path.with_stem(path.stem+'-details'),details,timeout)
    self.evaluate("Array.from(document.querySelectorAll('a')).find(e=>e.textContent.trim()==='Return to Production').click()")
    returned=shared_capture(self,path.with_stem(path.stem+'-return'),contract,timeout)
    self.evaluate("Array.from(document.querySelectorAll('button')).find(e=>e.textContent==='Reset').click()")
    result['return_verified']=shared_capture(self,path.with_stem(path.stem+'-reset'),contract,timeout)['ready']
    return result


if __name__=='__main__':
    inspector.readiness=readiness
    inspector.Browser.capture=capture
    raise SystemExit(inspector.main())
