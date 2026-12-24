import {cardActions, findObject, dropPlan, primaryOption} from "./simulator-actions.js";

export function bindSimulatorControls({root, state, choose, act, drop, menu, inspect, dismiss, help, toggleRail, openPanel}) {
  if (!root) return;
  const interactive = () => !state().busy && !state().game?.over;
  const cards = () => root.querySelectorAll("[data-sim-card]");
  let previewTimer, holdTimer, gesture = null, suppressClick = false;
  const preview = root.querySelector(".sim-hover-preview");
  function hidePreview() { clearTimeout(previewTimer); if (preview) preview.hidden = true; }
  function showPreview(button) {
    if (state().menu || state().help || gesture?.dragging || !preview) return;
    const image = button.querySelector("img");
    if (!image) return;
    preview.replaceChildren(image.cloneNode());
    const rect = button.getBoundingClientRect(), width = 210;
    const height = Math.min(320,innerHeight-24);
    preview.style.width = `${width}px`;
    preview.style.maxHeight = `${height}px`;
    preview.style.left = `${Math.max(8,Math.min(innerWidth-width-8,rect.right+14+width < innerWidth ? rect.right+14 : rect.left-width-14))}px`;
    preview.style.top = `${Math.max(8,Math.min(innerHeight-height-8,rect.top-height/3))}px`;
    preview.hidden = false;
  }
  function openMenu(button,x,y) { hidePreview(); menu({key:button.dataset.simCard,x,y}); }
  function clearDrag() {
    root.querySelector(".sim-drag-ghost")?.remove();
    root.classList.remove("is-dragging");
    root.querySelectorAll(".is-drop-candidate,.is-drag-over,.is-drag-source").forEach(el=>el.classList.remove("is-drop-candidate","is-drag-over","is-drag-source"));
    clearTimeout(holdTimer);
  }
  cards().forEach(button => {
    button.addEventListener("dragstart",event=>event.preventDefault());
    button.addEventListener("pointerenter",event => {
      if (event.pointerType === "touch") return;
      clearTimeout(previewTimer); previewTimer = setTimeout(()=>showPreview(button),220);
    });
    button.addEventListener("pointerleave",hidePreview);
    button.addEventListener("focus",()=>{ if (root.matches(":focus-within")) previewTimer=setTimeout(()=>showPreview(button),300); });
    button.addEventListener("blur",hidePreview);
    button.addEventListener("contextmenu",event=>{ event.preventDefault(); openMenu(button,event.clientX,event.clientY); });
    button.addEventListener("click",event=>{
      event.stopPropagation(); hidePreview();
      if (suppressClick) { suppressClick=false; return; }
      const {game,busy} = state(), object = findObject(game,button.dataset.simCard);
      if (!object) return;
      if (game.decision?.kind === "mulligan") { choose(button.dataset.simCard); return; }
      const options = !busy && cardActions(game,object);
      if (options?.length && !["window","priority"].includes(game.decision.kind)) { act(options[0].action); return; }
      const play = options && options.find(option=>[100,160,220].some(base=>option.action===base+object.key%40));
      if (play) { act(play.action); return; }
      const rect = button.getBoundingClientRect();
      openMenu(button,rect.right+8,rect.top);
    });
    button.addEventListener("pointerdown",event=>{
      if (event.button !== 0) return;
      const {game} = state(), object=findObject(game,button.dataset.simCard);
      gesture={key:button.dataset.simCard,x:event.clientX,y:event.clientY,pointer:event.pointerId,dragging:false,hide:event.shiftKey};
      if (event.pointerType === "touch") holdTimer=setTimeout(()=>{
        if (!gesture || gesture.dragging) return;
        suppressClick=true; gesture=null; openMenu(button,event.clientX,event.clientY);
      },500);
      if (!interactive() || !object || object.owner !== game.human_seat || !cardActions(game,object).some(o=>o.action>=100&&o.action<440)) gesture=null;
    });
    button.addEventListener("pointermove",event=>{
      if (!gesture || gesture.pointer !== event.pointerId) return;
      const distance=Math.hypot(event.clientX-gesture.x,event.clientY-gesture.y);
      if (distance>7) clearTimeout(holdTimer);
      if (!gesture.dragging && distance>7) {
        const {game}=state(), object=findObject(game,gesture.key);
        const zones=[...root.querySelectorAll("[data-sim-drop]")].filter(el=>dropPlan(game,object,el.dataset.simDrop,event.shiftKey,state().cards));
        if (!zones.length) { gesture=null; return; }
        gesture.dragging=true; gesture.hide=event.shiftKey; hidePreview();
        button.setPointerCapture?.(event.pointerId);
        button.classList.add("is-drag-source"); root.classList.add("is-dragging");
        zones.forEach(el=>el.classList.add("is-drop-candidate"));
        const ghost=document.createElement("div"); ghost.className="sim-drag-ghost";
        if (gesture.hide) ghost.innerHTML='<span class="sim-cardback">◈</span>';
        else { const image=button.querySelector("img"); if (image) ghost.append(image.cloneNode()); }
        ghost.style.width=`${Math.max(55,button.getBoundingClientRect().width)}px`;
        root.append(ghost);
      }
      if (gesture?.dragging) {
        event.preventDefault();
        const ghost=root.querySelector(".sim-drag-ghost");
        if (ghost) { ghost.style.left=`${event.clientX-25}px`; ghost.style.top=`${event.clientY-40}px`; }
        root.querySelectorAll(".is-drag-over").forEach(el=>el.classList.remove("is-drag-over"));
        document.elementFromPoint(event.clientX,event.clientY)?.closest(".is-drop-candidate")?.classList.add("is-drag-over");
      }
    });
    button.addEventListener("pointerup",event=>{
      clearTimeout(holdTimer);
      if (!gesture || gesture.pointer !== event.pointerId) return;
      const prior=gesture; gesture=null;
      if (!prior.dragging) return;
      event.preventDefault(); suppressClick=true;
      const zone=document.elementFromPoint(event.clientX,event.clientY)?.closest("[data-sim-drop]")?.dataset.simDrop;
      clearDrag();
      const {game}=state(), plan=dropPlan(game,findObject(game,prior.key),zone,prior.hide,state().cards);
      if (plan && interactive()) drop(plan);
      // Pointer capture normally delivers a click; don't swallow a later click
      // if the browser canceled that synthesized event.
      setTimeout(()=>{suppressClick=false;},0);
    });
    button.addEventListener("pointercancel",()=>{gesture=null;clearDrag();});
    button.addEventListener("lostpointercapture",()=>{if(gesture?.dragging){gesture=null;clearDrag();}});
  });
  root.querySelectorAll("[data-sim-rune]").forEach(button=>{
    button.addEventListener("click",()=>{
      const {game}=state(), index=Number(button.dataset.simRune);
      const option=game?.decision?.options.find(o=>o.action===460+index);
      if(!interactive()) return;
      if(option) act(option.action);
      else if(game?.decision?.options.some(o=>o.action===480+index)) {
        const rect=button.getBoundingClientRect(); menu({rune:index,x:rect.right+8,y:rect.top});
      }
    });
    button.addEventListener("contextmenu",event=>{
      event.preventDefault(); const rect=button.getBoundingClientRect();
      menu({rune:Number(button.dataset.simRune),x:rect.right+8,y:rect.top});
    });
  });
  root.querySelectorAll("[data-sim-inspect]").forEach(button=>button.onclick=()=>inspect(button.dataset.simInspect));
  root.querySelectorAll("[data-sim-panel]").forEach(button=>button.onclick=()=>openPanel(button.dataset.simPanel));
  root.querySelector("#sim-help-open")?.addEventListener("click",help);
  root.querySelector("#sim-help-close")?.addEventListener("click",dismiss);
  root.querySelector("#sim-rail-toggle")?.addEventListener("click",toggleRail);
  root.querySelector("#sim-menu-close")?.addEventListener("click",dismiss);
  root.querySelector(".sim-menu-shield")?.addEventListener("click",dismiss);
  root.querySelector(".sim-help-shield")?.addEventListener("click",event=>{if(event.target===event.currentTarget)dismiss();});
  const popover=root.querySelector(".sim-card-menu");
  if(popover) {
    const rect=popover.getBoundingClientRect();
    popover.style.left=`${Math.max(8,Math.min(innerWidth-rect.width-8,state().menu.x))}px`;
    popover.style.top=`${Math.max(8,Math.min(innerHeight-rect.height-8,state().menu.y))}px`;
    popover.querySelector("[data-ai-action]:not(:disabled),button:not(:disabled)")?.focus({preventScroll:true});
  }
  if(state().help) root.querySelector("#sim-help-close")?.focus({preventScroll:true});
  const hand=root.querySelector(".sim-hand .sim-card-row");
  const fitHand=()=>{
    if(!hand) return;
    const count=hand.querySelectorAll(".sim-card-wrap").length;
    const width=hand.querySelector(".sim-card-wrap")?.getBoundingClientRect().width||70;
    hand.style.setProperty("--hand-overlap",`${Math.min(width*.58,Math.max(0,(count*width+20-hand.clientWidth)/Math.max(1,count-1)))}px`);
  };
  fitHand();
  // The app rebinds on each render. Keep one listener and release its observer
  // when the old hand is detached, rather than accumulating resize handlers.
  if(hand && typeof ResizeObserver!=="undefined") {
    const observer=new ResizeObserver(()=>{if(!hand.isConnected)observer.disconnect();else fitHand();}); observer.observe(hand);
    root.addEventListener("sim-dispose",()=>observer.disconnect(),{once:true});
  }
  root.addEventListener("sim-dispose",()=>{hidePreview();clearTimeout(holdTimer);clearDrag();},{once:true});
  const keydown=event=>{
    if(!root.isConnected) return;
    const {game,busy,menu:opened,help:helpOpened}=state();
    if(event.key==="Escape") {event.preventDefault();hidePreview();dismiss();return;}
    if(event.target.closest("input,select,textarea,dialog,[contenteditable=true]")) return;
    if(opened||helpOpened) {
      if(event.key==="Tab") {
        const layer=root.querySelector(helpOpened?".sim-help-dialog":".sim-card-menu");
        const controls=[...layer.querySelectorAll("button:not(:disabled),a[href]")];
        const index=controls.indexOf(document.activeElement), next=(index+(event.shiftKey?-1:1)+controls.length)%controls.length;
        if(controls.length){event.preventDefault();controls[next].focus();}
      }
      return;
    }
    if(event.key==="?"&&!event.repeat){event.preventDefault();help();return;}
    if(event.code==="Space"&&!event.repeat&&!event.target.closest("button,a,summary,[role=tab]")&&!busy) {
      const option=primaryOption(game);
      if(option){event.preventDefault();act(option.action);}
    }
  };
  document.addEventListener("keydown",keydown);
  root.addEventListener("sim-dispose",()=>document.removeEventListener("keydown",keydown),{once:true});
}
