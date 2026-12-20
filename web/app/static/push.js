/* Portföy sayfası: bu cihazda bildirimleri aç / kapat / dene (ADR-035) */
(function () {
  const box = document.getElementById('push');
  if (!box) return;
  const state = box.querySelector('[data-state]');
  const msg = box.querySelector('[data-msg]');
  const btnOn = box.querySelector('[data-act=on]');
  const btnOff = box.querySelector('[data-act=off]');
  const btnTest = box.querySelector('[data-act=test]');
  const key = box.dataset.key;

  const ios = /iPhone|iPad|iPod/.test(navigator.userAgent);
  const standalone = window.matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
  const supported = 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;

  const show = (el, on) => { if (el) el.hidden = !on; };
  const say = (text, tone) => { msg.textContent = text || ''; msg.dataset.tone = tone || ''; };
  const setState = (text, tone) => { state.textContent = text; state.className = `pf-verdict ${tone || 'none'}`; };

  function keyBytes(b64) {
    const pad = '='.repeat((4 - (b64.length % 4)) % 4);
    const raw = atob((b64 + pad).replace(/-/g, '+').replace(/_/g, '/'));
    return Uint8Array.from(raw, (c) => c.charCodeAt(0));
  }

  async function post(url, body) {
    const r = await fetch(url, {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}),
    });
    let data = {};
    try { data = await r.json(); } catch (e) { /* boş yanıt */ }
    if (!r.ok || data.ok === false) throw new Error(data.error || `Sunucu yanıtı: ${r.status}`);
    return data;
  }

  async function registration() {
    return navigator.serviceWorker.register('/sw.js', { scope: '/' });
  }

  async function refresh() {
    show(btnOn, false); show(btnOff, false); show(btnTest, false);
    if (!supported) {
      if (ios && !standalone) {
        setState('Önce siteyi ana ekrana ekle', 'warn');
        show(box.querySelector('[data-ios]'), true);
        say('iPhone bildirimleri yalnızca ana ekrana eklenmiş sitelere gönderir.');
      } else {
        setState('Bu tarayıcı desteklemiyor', 'warn');
        say('Bildirim için telefonda Safari (ana ekrana eklenmiş) ya da Chrome kullan.');
      }
      return;
    }
    if (Notification.permission === 'denied') {
      setState('İzin kapalı', 'neg');
      say('Bu cihazda bildirim izni reddedilmiş. Telefonun ya da tarayıcının ayarlarından Finans Radarı için bildirim iznini aç, sonra sayfayı yenile.');
      return;
    }
    const reg = await registration();
    const sub = await reg.pushManager.getSubscription();
    if (sub) {
      setState('Bu cihaz bildirim alıyor', 'pos');
      show(btnOff, true); show(btnTest, true);
    } else {
      setState('Bu cihazda kapalı', '');
      show(btnOn, true);
    }
  }

  btnOn?.addEventListener('click', async () => {
    btnOn.disabled = true; say('');
    try {
      const perm = await Notification.requestPermission();
      if (perm !== 'granted') { await refresh(); return; }
      const reg = await registration();
      await navigator.serviceWorker.ready;
      const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(key) });
      await post('/bildirim/abone', sub.toJSON());
      say('Açıldı. Kontrol etmek için "Deneme bildirimi gönder"e dokun.', 'pos');
    } catch (e) {
      say(`Açılamadı: ${e.message}`, 'neg');
    } finally {
      btnOn.disabled = false;
      await refresh();
    }
  });

  btnOff?.addEventListener('click', async () => {
    btnOff.disabled = true; say('');
    try {
      const reg = await registration();
      const sub = await reg.pushManager.getSubscription();
      if (sub) {
        await post('/bildirim/kapat', { endpoint: sub.endpoint });
        await sub.unsubscribe();
      }
      say('Bu cihazda bildirimler kapatıldı.');
    } catch (e) {
      say(`Kapatılamadı: ${e.message}`, 'neg');
    } finally {
      btnOff.disabled = false;
      await refresh();
    }
  });

  btnTest?.addEventListener('click', async () => {
    btnTest.disabled = true; say('Gönderiliyor…');
    try {
      const r = await post('/bildirim/deneme');
      say(`Deneme bildirimi gönderildi (${r.sent} cihaz). Birkaç saniye içinde gelmezse bildirimleri kapatıp yeniden aç.`, 'pos');
    } catch (e) {
      say(e.message, 'neg');
    } finally {
      btnTest.disabled = false;
    }
  });

  refresh().catch((e) => say(`Bildirim durumu okunamadı: ${e.message}`, 'neg'));
})();
