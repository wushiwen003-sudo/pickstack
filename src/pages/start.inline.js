
/* 复制工具：优先 clipboard API，失败回落到 textarea + execCommand。 */
function copyText(text, el, label) {
  var done = function () { el.textContent = '已复制'; setTimeout(function () { el.textContent = label; }, 1600); };
  function fb() {
    var ta = document.createElement('textarea');
    ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.select();
    try { document.execCommand('copy'); done(); } catch (e) {}
    document.body.removeChild(ta);
  }
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(done).catch(fb);
  } else fb();
}

/* 查询示例：整块可点复制 */
document.querySelectorAll('.p').forEach(function (c) {
  c.addEventListener('click', function () {
    copyText(c.dataset.p, c.querySelector('.p-k span'), '复制');
  });
});
document.querySelectorAll('.fr-p').forEach(function (c) {
  c.addEventListener('click', function () {
    copyText(c.querySelector('.fr-q').textContent.trim(), c.querySelector('.fr-c'), '复制');
  });
});

/* Hero：发给 AI 安装（一键复制）+ 看怎么装（对话框：装 Skill / 用 CLI）。
   本实例为无鉴权模式：没有登录、没有 API Key、没有额度，所有工具直接调用。 */
(function () {
  var $ = function (id) { return document.getElementById(id); };
  var aiBtn = $('ai-copy'), aiBtnT = $('ai-copy-t'), hTip = $('h-tip');
  var cfgBtn = $('cfg-toggle'), howGet = $('how-get');
  if (!aiBtn) return;
  var aiTm = 0;

  function cfgText() {
    if (typeof ACCESS_TEXT === 'string' && ACCESS_TEXT) return ACCESS_TEXT;
    return '# 方式一：装 Skill（推荐）\n' +
      (typeof INSTALL_CMD === 'string' && INSTALL_CMD ? INSTALL_CMD : 'npx skills add pickstack/pickstack') +
      '\n\n# 方式二：用 CLI\n' + CLI_NAME + ' tools\n' +
      CLI_NAME + " call list_waves '{}'\n" +
      CLI_NAME + ' query "SELECT name FROM apps LIMIT 5"';
  }

  function showCfg() {
    var v = document.createElement('div');
    v.className = 'wa-mask';
    v.innerHTML = '<div class="wa-box wide" role="dialog" aria-label="接入方式">' +
      '<button type="button" class="wa-x" aria-label="关闭">×</button>' +
      '<h3>接入你的 AI</h3>' +
      '<p class="wa-sub">无需登录、无需 API Key。装 Skill 让 AI 自己查，或者用 CLI 直接调同一批工具。</p>' +
      '<div class="wa-ways">' +
      '<div class="wa-way"><b>方式一 · 装 Skill</b><p>把这一行发给你的 AI，它会自己装好：</p>' +
      '<code id="wa-skill"></code></div>' +
      '<div class="wa-way"><b>方式二 · 用 CLI</b><p>不装 Skill 也能查同样的数据：</p>' +
      '<code id="wa-cli"></code></div>' +
      '</div>' +
      '<textarea class="wa-prompt" readonly></textarea>' +
      '<button type="button" class="wa-btn g" data-act="copy">复制命令</button>' +
      '<p class="wa-works">CLI：' + CLI_NAME + ' tools / call / query　·　' + TOOL_TOTAL + ' 个工具全部开放　·　只读</p>' +
      '</div>';
    document.body.appendChild(v);
    var ta = v.querySelector('textarea');
    ta.value = cfgText();
    v.querySelector('#wa-skill').textContent =
      (typeof INSTALL_CMD === 'string' && INSTALL_CMD) ? INSTALL_CMD : 'npx skills add pickstack/pickstack';
    v.querySelector('#wa-cli').textContent =
      CLI_NAME + ' tools　·　' + CLI_NAME + " call list_waves '{}'　·　" + CLI_NAME + ' query "SELECT ..."';
    v.querySelector('.wa-x').onclick = function () { v.remove(); };
    v.onclick = function (e) { if (e.target === v) v.remove(); };
    var cp = v.querySelector('[data-act="copy"]');
    cp.onclick = function () {
      copyText(ta.value, { set textContent(t) { if (t === '复制命令') return; cp.textContent = '✓ 已复制'; } }, '复制命令');
    };
  }
  window.__showAccess = showCfg;

  aiBtn.addEventListener('click', function () {
    var label = '发给 AI 安装';
    aiBtn.style.minWidth = aiBtn.offsetWidth + 'px';
    copyText(freePrompt(), {
      set textContent(v) {
        if (v === label) return;
        clearTimeout(aiTm);
        aiBtnT.textContent = '✓ 已复制，去发给 AI';
        aiBtn.classList.add('ok');
        hTip.textContent = '已复制，粘贴发给 Claude Code、Codex、Cursor 或 Trae 对话框发送即可自动装好';
        hTip.classList.add('on');
        aiTm = setTimeout(function () { aiBtnT.textContent = label; aiBtn.classList.remove('ok'); }, 2200);
      }
    }, label);
  });
  if (cfgBtn) cfgBtn.addEventListener('click', showCfg);
  if (howGet) howGet.addEventListener('click', showCfg);
})();
