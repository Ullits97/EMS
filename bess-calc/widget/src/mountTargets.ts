// Mount-target discovery for the embed contract (SPEC §9).
//
// Classic contract (unchanged):  <div id="bess-calc" data-tenant=".." data-api=".."></div>
// Additionally, any element carrying a `data-bess-calc` attribute is a mount
// target, so a page can host several widgets or use its own container id:
//   <section data-bess-calc data-tenant="demo" data-api="https://.."></section>
//
// Elements are returned in document order, de-duplicated, and marked so that
// including widget.js twice does not mount the same element twice.

const MOUNTED_FLAG = "bessCalcMounted"; // -> data-bess-calc-mounted

export function findMountTargets(doc: Document = document): HTMLElement[] {
  const nodes = doc.querySelectorAll<HTMLElement>("#bess-calc, [data-bess-calc]");
  const targets: HTMLElement[] = [];
  nodes.forEach((el) => {
    if (el.dataset[MOUNTED_FLAG]) return;
    el.dataset[MOUNTED_FLAG] = "1";
    targets.push(el);
  });
  return targets;
}
