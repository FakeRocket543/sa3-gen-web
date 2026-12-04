import { chromium } from 'playwright';
const widths=[390,768,1280];
const browser=await chromium.launch();
for(const w of widths){
  const page=await browser.newPage({viewport:{width:w,height:900}});
  await page.goto('file://'+process.cwd()+'/ui_mock.html');
  await page.waitForTimeout(500);
  const res=await page.evaluate(()=>({vw:innerWidth,sw:document.documentElement.scrollWidth}));
  console.log(w, JSON.stringify(res));
}
await browser.close();