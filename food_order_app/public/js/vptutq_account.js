/* Presentation only; logout is a native authenticated form POST. */
(() => {
    "use strict";
    const menu=document.querySelector("[data-vpt-account-menu]");
    if(!menu)return;
    const trigger=menu.querySelector("summary");
    document.addEventListener("pointerdown",event=>{
        if(menu.open&&!menu.contains(event.target))menu.open=false;
    });
    document.addEventListener("focusin",event=>{
        if(menu.open&&!menu.contains(event.target))menu.open=false;
    });
    menu.addEventListener("keydown",event=>{
        if(event.key==="Escape"&&menu.open){event.preventDefault();menu.open=false;trigger.focus({preventScroll:true});}
    });
    window.addEventListener("pagehide",()=>{menu.open=false;});
})();
