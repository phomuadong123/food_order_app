/* Actual production function slices in pure fake DOM. No browser, no network. */
const fs=require("fs"),assert=require("assert"),path=require("path"),vm=require("vm");
const source=fs.readFileSync(process.argv[2] || path.join(__dirname,"../food_order_app/public/js/conference.js"),"utf8");
const part=(start,end)=>source.slice(source.indexOf(start),source.indexOf(end));
const d={activeElement:null,body:{},documentElement:{}};
function el(tag,attrs={},...children){
  let disabled=false;const callbacks={};
  const node={tag,attrs,children,callbacks,isConnected:true,menu:null,
    addEventListener(type,fn){callbacks[type]=fn;},setAttribute(){},
    focus(){assert(!disabled);d.activeElement=this;},
    closest(){return this.menu;},
    querySelector(){return null;}};
  Object.defineProperty(node,"disabled",{get(){return disabled;},set(v){disabled=v;if(v&&d.activeElement===node)d.activeElement=d.body;}});
  return node;
}
const dialog={open:false,contains:n=>n?.inside===true,replaceChildren(...children){this.children=children;},
  setAttribute(){},showModal(){this.open=true;},close(){this.open=false;}};
const context=vm.createContext({el,document:d,dialog,status(){},window:{}});
vm.runInContext("let dialogReturn=null;"+part("    function button(","    function select(")+part("    function modal(","    function excel(")+"\nthis.helpers={button,modalButton,modalFrom,modal,returnTarget:()=>dialogReturn};",context);
const h=context.helpers;
(async()=>{
  const a=h.modalButton("create",opener=>h.modalFrom(opener,"choice",[]));d.activeElement=a;
  await a.callbacks.click();assert.strictEqual(a.disabled,false);assert.strictEqual(h.returnTarget(),a);assert(dialog.open);
  dialog.close();dialog.onclose();assert.strictEqual(d.activeElement,a);assert.strictEqual(h.returnTarget(),null);
  const menuSummary=el("summary");const m=h.modalButton("detail",opener=>h.modalFrom(opener,"detail",[]));
  m.menu={querySelector:s=>{assert.strictEqual(s,":scope > summary");return menuSummary;}};
  d.activeElement=m;await m.callbacks.click();assert.strictEqual(h.returnTarget(),menuSummary);
  dialog.close();dialog.onclose();assert.strictEqual(d.activeElement,menuSummary);
  const chain=h.modalButton("create",opener=>h.modalFrom(opener,"choice",[]));d.activeElement=chain;await chain.callbacks.click();
  const original=h.returnTarget();dialog.close();h.modalFrom(original,"standalone",[]);dialog.onclose();assert.strictEqual(h.returnTarget(),chain);
  dialog.close();dialog.onclose();assert.strictEqual(d.activeElement,chain);
  const stale=h.modalButton("create",opener=>h.modalFrom(opener,"choice",[]));await stale.callbacks.click();stale.isConnected=false;dialog.close();dialog.onclose();assert.strictEqual(h.returnTarget(),null);
  assert(source.includes("const original=dialogReturn;dialog.close();try{await conferenceForm({},original)"));
  assert.strictEqual((source.match(/\bmodal\(/g)||[]).length,2);
  console.log("R79 modal focus pure PASS: disabled actual opener, menu summary, chained modal, disconnected target");
})().catch(e=>{console.error(e);process.exitCode=1;});
