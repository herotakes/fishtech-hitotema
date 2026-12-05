/**
 * Hero takes デモ：評価（あんやと・指名・改善のヒント）を Google フォームで受け、メールで知らせる。
 *
 * 使い方（くわしくは README の「評価を Google フォームで受ける」）:
 *   1. デモ用の Google アカウントで Apps Script のプロジェクトを作り、このファイルの中身を貼る
 *   2. setup() を一度だけ実行する（フォーム・回答のスプレッドシート・送信のトリガーを作る）
 *   3. スクリプト プロパティに COOP_EMAIL（漁協役）と FISHER_EMAIL_<船ID>（漁師役。例：FISHER_EMAIL_V001）を入れる
 *   4. ログに出た JSON を docs/data/feedback_form.json に保存して push する
 *
 * 評価の返し方：評価はすべて漁協に集まる。良い評価（あんやと・指名）は漁師にも直接届ける。
 * 改善のヒントは漁師には送らず、漁協から返す。
 *
 * メールアドレスはコードに書かない（スクリプト プロパティから読む）。
 */

const FORM_TITLE = 'Hero takes デモ 評価';
const SITE_URL = 'https://herotakes.github.io/fishtech-hitotema/';
const MAIL_NAME = 'Hero takes デモ';
const FISHER_QUOTA_MIN = 10; // 今日あと送れるメールがこれ未満なら、漁師役には送らず漁協役にだけ送る

// 質問（キーは docs/data/feedback_form.json の entry のキーと同じ）
const Q = {
  record_id: '記録ID',
  viewer: '見る人',
  rating: '評価',
  comment: 'ひと言',
  name: 'お店・お名前',
};
const VIEWERS = { buyer: '仲卸', shop: 'お店', consumer: '消費者' };
const RATINGS = { thanks: 'あんやと', nominate: 'この船を指名したい', hint: '改善のヒント' };
const GOOD_RATINGS = [RATINGS.thanks, RATINGS.nominate]; // 漁師にも直接届ける評価
const SUBJECT_TAG = { [RATINGS.thanks]: '【あんやと】', [RATINGS.nominate]: '【指名】', [RATINGS.hint]: '【改善のヒント】' };
const FROM_WORD = { [VIEWERS.buyer]: '仲卸さん', [VIEWERS.shop]: 'お店', [VIEWERS.consumer]: 'お客さん' };


// ======== setup：一度だけ実行する ========

function setup() {
  const props = PropertiesService.getScriptProperties();
  const formId = props.getProperty('FORM_ID');
  if (formId) {
    Logger.log('すでに作ってあります（二重に作らないため、何もしません）。作り直すときは、スクリプト プロパティの FORM_ID を消してから実行してください');
    logFormInfo_(FormApp.openById(formId));
    return;
  }

  const form = FormApp.create(FORM_TITLE);
  form.setDescription('Fish×Tech ハッカソンのデモ用のフォームです。記録の画面から送られた評価が、漁協（と、良い評価は漁師）に届きます。');
  form.setCollectEmail(false);          // メールアドレスは集めない
  try { form.setRequireLogin(false); } catch (e) { /* 一般のアカウントでは設定できない（もともとログイン不要） */ }
  form.setConfirmationMessage('送りました。ありがとうございます。');

  form.addTextItem().setTitle(Q.record_id).setRequired(true);
  form.addMultipleChoiceItem().setTitle(Q.viewer)
    .setChoiceValues([VIEWERS.buyer, VIEWERS.shop, VIEWERS.consumer]).setRequired(true);
  form.addMultipleChoiceItem().setTitle(Q.rating)
    .setChoiceValues([RATINGS.thanks, RATINGS.nominate, RATINGS.hint]).setRequired(true);
  form.addParagraphTextItem().setTitle(Q.comment).setHelpText('任意。改善のヒントもこちらに');
  form.addTextItem().setTitle(Q.name).setHelpText('任意');

  const ss = SpreadsheetApp.create(FORM_TITLE + '（回答）');
  form.setDestination(FormApp.DestinationType.SPREADSHEET, ss.getId());

  ScriptApp.newTrigger('onFormSubmit').forForm(form).onFormSubmit().create();

  props.setProperty('FORM_ID', form.getId());
  props.setProperty('SHEET_ID', ss.getId());
  Logger.log('フォーム（編集）：' + form.getEditUrl());
  Logger.log('回答のスプレッドシート：' + ss.getUrl());
  logFormInfo_(form);
}

/** formResponse のURL・entry 番号・ひな形のURL・feedback_form.json に貼る JSON をログに出す */
function logFormInfo_(form) {
  const entry = entryIds_(form);
  const viewUrl = form.getPublishedUrl().replace(/\?.*$/, '');
  const responseUrl = viewUrl.replace(/\/viewform$/, '/formResponse');
  Logger.log('formResponse のURL：' + responseUrl);
  Object.keys(Q).forEach(function (k) { Logger.log('  ' + Q[k] + '：' + entry[k]); });
  Logger.log('記録IDと見る人を入れて開くURL（ひな形）：' + viewUrl + '?usp=pp_url&' +
    entry.record_id + '=<記録ID>&' + entry.viewer + '=' + encodeURIComponent(VIEWERS.buyer));
  const json = {
    response_url: responseUrl,
    view_url: viewUrl,
    entry: entry,
    values: {
      viewer: { buyer: VIEWERS.buyer, shop: VIEWERS.shop },
      rating: { thanks: RATINGS.thanks, nominate: RATINGS.nominate },
    },
  };
  Logger.log('↓ これを docs/data/feedback_form.json に保存する\n' + JSON.stringify(json, null, 2));
}

/**
 * 質問ごとの entry 番号（entry.123456）を調べる。
 * FormApp の質問の ID は entry 番号と違うので、仮の答えで「事前入力のURL」を作り、そこから取り出す。
 */
function entryIds_(form) {
  const resp = form.createResponse();
  const marks = {}; // 仮の答え → キー
  form.getItems().forEach(function (item) {
    const key = Object.keys(Q).find(function (k) { return Q[k] === item.getTitle(); });
    if (!key) return;
    let value;
    switch (item.getType()) {
      case FormApp.ItemType.TEXT:
        value = 'mark-' + key;
        resp.withItemResponse(item.asTextItem().createResponse(value));
        break;
      case FormApp.ItemType.PARAGRAPH_TEXT:
        value = 'mark-' + key;
        resp.withItemResponse(item.asParagraphTextItem().createResponse(value));
        break;
      case FormApp.ItemType.MULTIPLE_CHOICE:
        value = item.asMultipleChoiceItem().getChoices()[0].getValue();
        resp.withItemResponse(item.asMultipleChoiceItem().createResponse(value));
        break;
      default:
        return;
    }
    marks[value] = key;
  });
  const entry = {};
  const query = resp.toPrefilledUrl().split('?')[1] || '';
  query.split('&').forEach(function (pair) {
    const kv = pair.split('=');
    const value = decodeURIComponent((kv[1] || '').replace(/\+/g, ' '));
    if (/^entry\.\d+$/.test(kv[0]) && marks[value]) entry[marks[value]] = kv[0];
  });
  return entry;
}


// ======== onFormSubmit：答えを受けてメールを出す ========

function onFormSubmit(e) {
  const ans = {};
  e.response.getItemResponses().forEach(function (r) { ans[r.getItem().getTitle()] = r.getResponse(); });
  const recordId = String(ans[Q.record_id] || '').trim();
  const viewer = ans[Q.viewer] || '';
  const rating = ans[Q.rating] || '';
  const comment = String(ans[Q.comment] || '').trim();
  const name = String(ans[Q.name] || '').trim();
  const at = Utilities.formatDate(e.response.getTimestamp(), 'Asia/Tokyo', 'yyyy-MM-dd HH:mm');

  const info = lookup_(recordId);
  const vesselName = info.vessel.vessel_name || '（船名不明）';
  const subject = (SUBJECT_TAG[rating] || '【評価】') + vesselName + 'の' + (info.brands.join('・') || '魚') +
    'に、' + (FROM_WORD[viewer] || viewer || 'どなたか') + 'から';

  const props = PropertiesService.getScriptProperties();
  const coop = props.getProperty('COOP_EMAIL');
  const vesselId = info.record.vessel_id || '';
  const fisherKey = 'FISHER_EMAIL_' + vesselId;
  const fisher = vesselId ? props.getProperty(fisherKey) : null;
  const quota = MailApp.getRemainingDailyQuota();

  // 漁師役に送るか
  let fisherNote;
  let toFisher = false;
  if (GOOD_RATINGS.indexOf(rating) < 0) {
    fisherNote = '漁師役には送っていません（改善のヒントは漁協から返す）';
  } else if (!vesselId) {
    fisherNote = '漁師役には送っていません（記録が見つからず、船が分からない）';
  } else if (!fisher) {
    fisherNote = '漁師役には送っていません（スクリプト プロパティ ' + fisherKey + ' が無い）';
  } else if (quota < FISHER_QUOTA_MIN) {
    fisherNote = '漁師役には送っていません（今日送れるメールの残りが ' + quota + ' 通で、' + FISHER_QUOTA_MIN + ' 通未満のため）';
  } else {
    fisherNote = '漁師役にも同じ内容を送りました';
    toFisher = true;
  }

  const lines = [
    vesselName + (info.vessel.fisher_name ? '（' + info.vessel.fisher_name + 'さん）' : '') + ' の記録に、評価が届きました。',
    '',
    '評価　　：' + rating,
    '見る人　：' + viewer,
    '銘柄　　：' + (info.brands.join('・') || '（不明）'),
    'ひと言　：' + (comment || '（なし）'),
    'お店・お名前：' + (name || '（なし）'),
    '受け取り：' + at,
    '記録ID　：' + recordId,
    '',
    '記録の画面：' + info.url,
  ];
  if (!info.found) lines.push('', '※ 記録が見つからなかったため、船名・銘柄は分かりません（記録IDを確かめてください）');

  let sent = 0;
  if (coop) {
    MailApp.sendEmail({ to: coop, subject: subject, name: MAIL_NAME,
      body: lines.concat(['', '― 漁協役の方へ：' + fisherNote]).join('\n') });
    sent++;
  } else {
    Logger.log('COOP_EMAIL が無いので、漁協役には送りませんでした');
  }
  if (toFisher) {
    MailApp.sendEmail({ to: fisher, subject: subject, name: MAIL_NAME, body: lines.join('\n') });
    sent++;
  }
  Logger.log('記録ID ' + recordId + '／' + rating + '／' + viewer + '：' + sent + ' 通送りました。' + fisherNote +
    '。今日あと送れるメール：' + MailApp.getRemainingDailyQuota() + ' 通');
}

/** GitHub Pages から記録と船の情報を引く。引けなくても、分かる範囲で返す */
function lookup_(recordId) {
  const out = { found: false, record: {}, vessel: {}, brands: [], url: SITE_URL + 'record.html?id=latest' };
  if (/^[A-Za-z0-9_-]+$/.test(recordId)) {
    const tries = [
      ['records/' + recordId + '.json', true],
      ['records/prepared/' + recordId + '.json', true],
      ['records/latest.json', false],
    ];
    for (let i = 0; i < tries.length; i++) {
      const rec = fetchJson_(tries[i][0]);
      if (rec && rec.record_id === recordId) {
        out.found = true;
        out.record = rec;
        // prepared の記録は ID で開ける。ライブの記録は latest.json にしか無いので id=latest
        if (tries[i][1]) out.url = SITE_URL + 'record.html?id=' + encodeURIComponent(recordId);
        break;
      }
    }
  }
  const vessels = fetchJson_('data/vessels.json');
  if (Array.isArray(vessels) && out.record.vessel_id) {
    out.vessel = vessels.find(function (v) { return v.vessel_id === out.record.vessel_id; }) || {};
  }
  (out.record.events || []).forEach(function (ev) {
    if (ev.brand_name && out.brands.indexOf(ev.brand_name) < 0) out.brands.push(ev.brand_name);
  });
  return out;
}

function fetchJson_(path) {
  try {
    const r = UrlFetchApp.fetch(SITE_URL + path + '?t=' + Date.now(), { muteHttpExceptions: true });
    if (r.getResponseCode() !== 200) return null;
    return JSON.parse(r.getContentText('UTF-8'));
  } catch (err) {
    Logger.log(path + ' を読めませんでした：' + err);
    return null;
  }
}
