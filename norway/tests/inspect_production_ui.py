"""Inspect Production and field evidence with the shared isolated browser."""
import importlib.util
from pathlib import Path
import sys


path = Path(__file__).resolve().parents[3] / '.tools/inspect_streamlit.py'
spec = importlib.util.spec_from_file_location('shared_streamlit_inspector', path)
inspector = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inspector)
shared_readiness = inspector.readiness
shared_capture = inspector.Browser.capture
select_recommended = '--select-recommended' in sys.argv
if select_recommended:
    sys.argv.remove('--select-recommended')
manual_scenario = '--manual-scenario' in sys.argv
if manual_scenario:
    sys.argv.remove('--manual-scenario')
field_evidence = '--field-evidence' in sys.argv
if field_evidence:
    sys.argv.remove('--field-evidence')


def readiness(texts, selectors):
    contract = shared_readiness(texts, selectors)
    # A new loader can be observable before documentElement exists. All shared
    # readiness, security, document fences and cleanup checks remain in force.
    return "(()=>{if(!document.documentElement)return {ready:false,errors:[]};return " + contract + ";})()"


def forecast_review(self, path, contract, timeout):
    if self.evaluate("Array.from(document.querySelectorAll('h3')).some(e=>e.textContent==='Forecast review')"):
        self.evaluate("Array.from(document.querySelectorAll('h3')).find(e=>e.textContent==='Forecast review').scrollIntoView({block:'start'})")
        result = shared_capture(self, path.with_stem(path.stem + '-forecast-review'), contract, timeout)
        self.evaluate("document.querySelector('[data-testid=stMain]').scrollTo(0,0)")
        return result


def render_checks(self):
    return self.evaluate("""(()=>{const panels=['production_outlook_panel','maintenance_outlook_panel'].map(key=>{
      const e=document.querySelector('.st-key-'+key);
      if(!e)return {key,missing:true};
      let border=e;
      for(let p=e;p && p!==document.body;p=p.parentElement){
        if(parseFloat(getComputedStyle(p).borderTopWidth)>0){border=p;break;}}
      const r=border.getBoundingClientRect();
      return {key,top:r.top,bottom:r.bottom,height:r.height,left:r.left,right:r.right,
        buttons:Array.from(e.querySelectorAll('button')).map(b=>{const q=b.getBoundingClientRect();
          return {text:b.textContent,top:q.top,bottom:q.bottom,left:q.left,right:q.right};})};});
      const bounds=e=>{if(!e)return null;const r=e.getBoundingClientRect();
        return {top:r.top,bottom:r.bottom,left:r.left,right:r.right,width:r.width,height:r.height};};
      const workbench=Object.fromEntries(['forecast_workbench','forecast_bridge_panel','selected_adjustments_panel','forecast_field_editor'].map(key=>
        [key,bounds(document.querySelector('.st-key-'+key))]));
      workbench.summary=document.querySelector('.st-key-selected_adjustment_totals')?.innerText;
      workbench.table=bounds(document.querySelector('.st-key-forecast_field_editor [data-testid=stDataFrame]'));
      workbench.headings=Array.from(document.querySelectorAll('h3')).map(e=>e.textContent);
      return {panels,workbench,main_scroll_top:document.querySelector('[data-testid=stMain]')?.scrollTop,
      reporting_header:bounds(Array.from(document.querySelectorAll('[data-testid=stMain] [data-testid=stMarkdownContainer]')).find(e=>e.textContent.trim().startsWith('Norwegian gas review'))),
      charts:Array.from(document.querySelectorAll('.js-plotly-plot')).map(e=>({
      names:e.data.map(t=>t.name),meta:e.layout.meta,
      bounds:bounds(e),height:e._fullLayout.height,
      annotations:Array.from(e.querySelectorAll('.annotation-text')).map(t=>({text:t.textContent,...bounds(t)})),
      plot_height:e._fullLayout._size.h,
      plot_top:e.getBoundingClientRect().top+e._fullLayout._size.t,
      plot_bottom:e.getBoundingClientRect().top+e._fullLayout._size.t+e._fullLayout._size.h,
      legend_top:e.querySelector('.legend')?.getBoundingClientRect().top,
      ticks:Array.from(e.querySelectorAll('.xtick text')).map(t=>({text:t.textContent,
        left:t.getBoundingClientRect().left,right:t.getBoundingClientRect().right}))}))};})()""")


def fields_capture(self,path,contract,timeout):
    self.evaluate("Array.from(document.querySelectorAll('a')).find(e=>e.textContent.trim()==='Fields').click()")
    # Expander titles are layout summaries, outside the element blocks searched
    # by shared text readiness. Require that title explicitly, then verify its
    # opened contents separately rather than dropping coverage of the evidence.
    fields_contract="(()=>{const r="+readiness(['Recommendation evidence'],['.js-plotly-plot .main-svg path'])+";r.ready=r.ready && Array.from(document.querySelectorAll('summary')).some(e=>e.textContent.includes('Evidence & technical details'));return r;})()"
    # The existing field selector is searchable; use only the isolated browser.
    initial=shared_capture(self,path.with_stem(path.stem+'-fields-initial'),fields_contract,timeout)
    point=self.evaluate("(()=>{const r=document.querySelector('[data-testid=stSelectbox] [role=combobox]').getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2};})()")
    # BaseWeb opens this selector on pointer events, not a synthetic DOM click.
    self.call('Input.dispatchMouseEvent',{'type':'mousePressed',**point,'button':'left','clickCount':1})
    self.call('Input.dispatchMouseEvent',{'type':'mouseReleased',**point,'button':'left','clickCount':1})
    self.call('Input.insertText',{'text':'Duva'})
    self.evaluate("""new Promise((resolve,reject)=>{const end=Date.now()+5000;
      const pick=()=>{const option=Array.from(document.querySelectorAll('[role=option]')).find(e=>e.textContent.trim().toLowerCase()==='duva');
        if(option){option.click();resolve(true);}else if(Date.now()>end){reject(Error('Duva field option unavailable'));}
        else setTimeout(pick,100);};pick();})""")
    # The selector now names the field once; the redundant bold field heading
    # was intentionally removed. Still require the actual selected field.
    duva_contract="(()=>{const r="+fields_contract+";r.ready=r.ready && document.querySelector('[data-testid=stSelectbox] input')?.value.toLowerCase()==='duva';return r;})()"
    result=shared_capture(self,path.with_stem(path.stem+'-fields'),duva_contract,timeout)
    result['field_checks']=self.evaluate("""(()=>{const bounds=e=>{const r=e.getBoundingClientRect();return {top:r.top,bottom:r.bottom,left:r.left,right:r.right};};
      return {text:document.querySelector('[data-testid=stMain]')?.innerText,
        controls:Array.from(document.querySelectorAll('[data-testid=stMain] button')).filter(e=>e.getBoundingClientRect().height).map(e=>({text:e.textContent,...bounds(e)})),
        charts:Array.from(document.querySelectorAll('.js-plotly-plot')).map(e=>({names:e.data.map(t=>t.name),...bounds(e)}))};})()""")
    self.evaluate("Array.from(document.querySelectorAll('summary')).find(e=>e.textContent.includes('Evidence & technical details')).click()")
    self.evaluate("Array.from(document.querySelectorAll('summary')).find(e=>e.textContent.includes('Evidence & technical details')).scrollIntoView({block:'start'})")
    details_contract="(()=>{const r="+readiness([],['.js-plotly-plot .main-svg path'])+";const summary=Array.from(document.querySelectorAll('summary')).find(e=>e.textContent.includes('Evidence & technical details'));const details=summary?.closest('details');r.ready=r.ready && !!details?.open && !!details.querySelector('.js-plotly-plot .main-svg path');return r;})()"
    result['technical_details']=shared_capture(self,path.with_stem(path.stem+'-fields-details'),details_contract,timeout)
    self.evaluate("Array.from(document.querySelectorAll('a')).find(e=>e.textContent.trim()==='Return to Production').click()")
    returned=shared_capture(self,path.with_stem(path.stem+'-return'),contract,timeout)
    result['return_verified']=returned['ready']
    Path(initial['file']).unlink()
    Path(returned['file']).unlink()
    return result


def capture(self, path, contract, timeout):
    # Resizing after a scrolled review can retain a small document offset behind
    # Streamlit's sticky navigation. Start each landing capture at the true top.
    self.evaluate("window.scrollTo(0,0);document.scrollingElement?.scrollTo(0,0);document.querySelector('[data-testid=stMain]')?.scrollTo(0,0)")
    result = shared_capture(self, path, contract, timeout)
    # Streamlit can restore scroll after viewport reflow. Reset again only once
    # its rendered page has settled, then repeat the complete capture fence.
    self.evaluate("window.scrollTo(0,0);document.scrollingElement?.scrollTo(0,0);document.querySelector('[data-testid=stMain]')?.scrollTo(0,0)")
    result = shared_capture(self, path, contract, timeout)
    result['render_checks'] = render_checks(self)
    result['forecast_review'] = forecast_review(self, path, contract, timeout)
    if select_recommended or manual_scenario:
        if manual_scenario:
            url = self.current_document()['url'].split('?')[0] + '?field_change=0.01'
            self.call('Page.navigate', {'url': url})
        else:
            self.evaluate("Array.from(document.querySelectorAll('button')).find(e=>e.textContent==='Use recommended changes').click()")
        selected_contract = """(()=>{const result=""" + contract + """;
          const chart=Array.from(document.querySelectorAll('.js-plotly-plot')).find(e=>e.layout?.meta?.review_steps);
          result.ready=result.ready && !!chart && Math.abs(chart.layout.meta.selected_mcm_d)>0;
          return result;})()"""
        selected_path = path.with_stem(path.stem + '-selected')
        selected = shared_capture(self, selected_path, selected_contract, timeout)
        selected['render_checks'] = render_checks(self)
        selected['forecast_review'] = forecast_review(self, selected_path, selected_contract, timeout)
        result['selected_scenario'] = selected
        self.evaluate("Array.from(document.querySelectorAll('button')).find(e=>e.textContent==='Reset').click()")
        reset_contract = """(()=>{const result=""" + contract + """;
          const chart=Array.from(document.querySelectorAll('.js-plotly-plot')).find(e=>e.layout?.meta?.review_steps);
          result.ready=result.ready && !!chart && chart.layout.meta.selected_mcm_d===0;
          return result;})()"""
        # Reuse the checked capture fence to settle Reset before the next width.
        reset = shared_capture(self, path.with_stem(path.stem + '-reset'), reset_contract, timeout)
        result['reset_verified'] = reset['ready']
        Path(reset['file']).unlink()
    if field_evidence:
        result['fields']=fields_capture(self,path,contract,timeout)
    return result


if __name__ == '__main__':
    inspector.readiness = readiness
    inspector.Browser.capture = capture
    raise SystemExit(inspector.main())
