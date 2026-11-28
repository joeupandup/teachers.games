import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';

const bridge = readFileSync(new URL('../app/static/revival/lesson-bridge.js', import.meta.url), 'utf8');
const wrapper = readFileSync(new URL('../app/static/revival/lesson-wrapper.js', import.meta.url), 'utf8');

test('D59 bridge shapes and direction are enforced', () => {
  const result = runInNewContext(bridge + `
    const b = CBGLessonBridge, key = 'a'.repeat(32), lesson = 'l' + 'b'.repeat(20);
    const hello = {classboard: 1, type: 'hello', accepts: [1, 3], board: key};
    const pause = {classboard: 3, type: 'pause', on: true};
    const ready = {classboard: 3, type: 'ready', fits: true, lesson, play: 'turn', set: null, deal: {before: 0, take: 4, after: 0}};
    const no = {classboard: 3, type: 'ready', fits: false, lesson, reason: 'checks', playing: lesson};
    const state = {format: 'cbg-party/1', lesson, teams: 1, start: 0, bookmark: 0, lap: 1, stars: [0],
      practise: [], asked: 0, games: 0, game: {left: 1, next: 0, stars: [0], warm: 2, skipped: 0, skippedItems: [], helped: 0}};
    JSON.stringify([
      b.launch({type:'cbg:frame-launch', mode:'lesson', key}), b.launch({mode:'lesson', key}),
      b.launch({type:'cbg:frame-launch', mode:'lesson', key:key+'\\n'}),
      b.relay(b.envelope(key, hello), key, true), b.relay(b.envelope(key, hello), key, false),
      b.relay(b.envelope(key, pause), key, false), b.relay(b.envelope(key, pause), key, true),
      b.gameMessage({...hello, board: ''}, null),
      b.gameMessage(ready, key), b.gameMessage({...ready, play: 'native'}, key),
      b.gameMessage(no, key), b.gameMessage({...no, red:['pictures']}, key),
      b.gameMessage({classboard:3,type:'progress',state}, key),
      b.gameMessage({classboard:3,type:'progress',state:{...state,game:{...state.game,warm:1}}}, key)
    ]);
  `);
  assert.deepEqual(JSON.parse(result), [true, false, false, true, false, true, false, false, true, false, false, false, false, true]);
});

test('FM3 refusals have one reason and only the three distinct consumer red IDs', () => {
  const result = runInNewContext(bridge + `
    const {envelope, relay} = CBGLessonBridge;
    const key = 'a'.repeat(32), lesson = 'l' + 'b'.repeat(20);
    const refusal = {classboard: 3, type: 'ready', lesson, fits: false, reason: 'checks', playing: lesson};
    const accepted = [
      {...refusal, red: ['email']}, {...refusal, red: ['blocked-word', 'email', 'link']},
      {...refusal, lesson: null, reason: 'unreadable'}, {...refusal, reason: 'format'}, {...refusal, reason: 'too-big'},
      {...refusal, reason: 'cannot-start', playing: null},
    ];
    const rejected = [
      refusal, {...refusal, red: []}, {...refusal, red: [,'email']}, {...refusal, red: ['email','email']},
      {...refusal, red: ['blocked-word', 'email', 'link', 'format']}, {...refusal, red: ['phone-number']},
      {...refusal, red: ['link-or-email']}, {...refusal, red: ['Link']}, {...refusal, red: 'link'},
      {...refusal, reason: 'unreadable', red: ['link']}, {...refusal, reason: 'cannot-start'},
      {...refusal, reason: 'cannot-start', playing: null, red: ['link']},
      {...refusal, reason: 'format', playing: null}, {...refusal, red: ['link'], playing: null},
      {...refusal, reason: 'unknown'}, {...refusal, red: ['link'], detail: 'unexpected'},
    ];
    JSON.stringify({accepted: accepted.every(message => relay(envelope(key, message), key, true)),
      rejected: rejected.every(message => !relay(envelope(key, message), key, true)),
      fromBoard: relay(envelope(key, accepted[0]), key, false), wrongNonce: relay(envelope(key, accepted[0]), 'b'.repeat(32), true)});
  `);
  assert.deepEqual(JSON.parse(result), {accepted: true, rejected: true, fromBoard: false, wrongNonce: false});
});

test('wrapper waits for its exact parent, echoes the nonce and counts real loads', () => {
  const setup = `
    const location = {origin: 'https://teacher.example'};
    const out = [], inner = [], handlers = {};
    let focused = 0;
    const parent = {postMessage: (x, target) => out.push([x, target])};
    const game = {contentWindow:{postMessage:(x,target)=>inner.push([x,target])}, setAttribute(name,value){this[name]=value;},
      addEventListener(name, action){handlers[name]=action;},focus(){focused++;}};
    const document = {body:{dataset:{gameEntry:'/play-frame/demo/_lesson/2'}, append(){}},createElement:()=>game};
    const window = {parent,addEventListener: (_type, action) => {handlers.message = action;}};
  `;
  const checks = `
    const key = 'a'.repeat(32), launch = {type:'cbg:frame-launch', mode:'lesson', key};
    const gameHello = {type:'hello', classboard:1, accepts:[3], board:key};
    const lesson = {format:'cbg-lesson/1', title:'My lesson', groups:[], cards:[],sentences:[],questions:[]};
    const session = {mode:'single',ui:'en',sound:true,voice:false,turn:true,think:5,rail:'right',length:'whole'};
    const message = {type:'lesson',classboard:3,lesson,session,label:{title:lesson.title,badge:'teachers-games'}};
    const fromParent = data => ({source:parent,origin:location.origin,data});
    handlers.message({source:parent,origin:'https://elsewhere.example',data:launch});
    const ignoredParent = !game.src;
    handlers.message(fromParent(launch));
    handlers.message({source:game.contentWindow,origin:location.origin,data:gameHello});
    handlers.message({source:game.contentWindow,origin:'null',data:gameHello});
    handlers.load(); handlers.load();
    handlers.message(fromParent(CBGLessonBridge.envelope('b'.repeat(32), message)));
    handlers.message(fromParent(CBGLessonBridge.envelope(key, message)));
    handlers.message(fromParent(CBGLessonBridge.envelope(key, message)));
    JSON.stringify({out,inner,ignoredParent,focused,src:game.src,sandbox:game.sandbox,referrer:game.referrerPolicy,allow:game.allow});
  `;
  const result = JSON.parse(runInNewContext(setup + bridge + wrapper + checks, {URL, performance}));
  assert.equal(result.ignoredParent, true);
  assert.equal(result.src, 'https://teacher.example/play-frame/demo/_lesson/2#classboard=' + 'a'.repeat(32));
  assert.equal(result.sandbox, 'allow-scripts');
  assert.equal(result.referrer, 'no-referrer');
  assert.equal(result.allow, 'autoplay');
  assert.equal(result.focused, 1);
  assert.equal(result.inner.length, 1);
  assert.equal(result.inner[0][1], '*');
  assert.deepEqual(result.out.map(([data]) => [data.type, data.event || data.message?.type, data.n]), [
    ['cbg:wrapper', 'ready', undefined], ['cbg:wrapper', 'load', 1],
    ['cbg:frame-relay', 'hello', undefined], ['cbg:wrapper', 'load', 2],
  ]);
  assert.ok(result.out.every(([, target]) => target === 'https://teacher.example'));
});

test('board sends once per matching load under the current trusted wrapper', () => {
  const result = runInNewContext(`
    const location = {origin:'https://teacher.example'};
    const out = [], accepted = [];
    let received, failures = 0, focus = 0;
    const addEventListener = (type, callback) => {received = callback;};
    const removeEventListener = () => {};
    const setTimeout = () => 1, clearTimeout = () => {};
    const crypto = {getRandomValues: data => data.fill(0x12)};
    const frame = {contentWindow:{postMessage:(msg,target)=>out.push([msg,target])},isConnected:true,
      focus:()=>focus++};
  ` + bridge + `
    const key = '12'.repeat(16), lessonKey = 'l'+'b'.repeat(20);
    const lesson = {format:'cbg-lesson/1',title:'Preview',groups:[],cards:[],sentences:[],questions:[]};
    const data = {key:lessonKey,askCount:4,message:{classboard:3,type:'lesson',lesson,
      label:{title:'Preview',badge:'teachers-games'},session:{mode:'single',ui:'en',sound:true,voice:false,
      turn:true,think:5,rail:'right',length:'whole'}}};
    let untrustedRefused = false;
    try {CBGLessonBridge.attach(frame,{wrapper:'/game'},data);} catch {untrustedRefused=true;}
    CBGLessonBridge.attach(frame,{release:{lesson:{turn:true}},wrapper:'/lesson-player/demo/1'},data,
      {ready: msg=>accepted.push(msg), failure:()=>failures++});
    const send = (msg, origin=location.origin, source=frame.contentWindow) => received({origin,source,data:msg});
    const ready = {type:'cbg:wrapper',event:'ready'};
    const load = n => ({type:'cbg:wrapper',event:'load',key,n});
    const hello = board => CBGLessonBridge.envelope(key,{classboard:1,type:'hello',accepts:[3],board});
    send(ready,'https://elsewhere.example'); send(ready,location.origin,{}); send(ready);
    send(hello(key)); send(load(2)); send(hello(key)); send(load(1));
    send(hello('00'.repeat(16))); send(hello(key)); send(hello(key));
    send(CBGLessonBridge.envelope(key,{classboard:3,type:'ready',lesson:lessonKey,fits:true,play:'turn',set:null,
      deal:{before:0,take:4,after:0}}));
    send(load(1)); send(hello(key)); send(load(2)); send(hello(key));
    JSON.stringify({untrustedRefused,out,accepted,failures,focus,src:frame.src,allow:frame.allow,referrer:frame.referrerPolicy});
  `, {URL, performance});
  const value = JSON.parse(result);
  assert.equal(value.untrustedRefused, true);
  assert.equal(value.src, 'https://teacher.example/lesson-player/demo/1');
  assert.equal(value.referrer, 'no-referrer');
  assert.equal(value.allow, 'autoplay');
  assert.equal(value.focus, 2);
  assert.equal(value.failures, 0);
  assert.equal(value.accepted.length, 1);
  assert.deepEqual(value.out.map(([msg]) => msg.type), ['cbg:frame-launch', 'cbg:frame-relay', 'cbg:frame-relay']);
  assert.ok(value.out.every(([, origin]) => origin === 'https://teacher.example'));
});
