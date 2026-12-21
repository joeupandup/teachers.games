import {farmLabels} from "./farm-labels.mjs";
import {fieldLabels} from "./field-labels.mjs";
// Match the supplied Game-Well.svg relief in every writing system. The words
// name the well through which the avatar travels. Keep the website name as is.
export const marks = {
  en: ["Game", " Well"],
  "zh-TW": ["遊戲", "之井"],
  es: ["Pozo de", " Juegos"],
  ru: ["Колодец", " игр"],
  vi: ["Giếng", " Trò Chơi"],
  th: ["บ่อน้ำ", "แห่งเกม"],
  "ms-MY": ["Telaga", " Permainan"],
  ko: ["게임", " 우물"],
  ja: ["ゲーム", "の井戸"],
  "zh-Hans": ["游戏", "之井"]
};
export const labels = Object.fromEntries(Object.entries(marks).map(([code, words]) => [code,words.join("")]));
export const symbol = code => "game-well" + (code==="en" ? "" : "-"+code) + ".svg";
export function translate(locale, input) {
  const name=labels[locale];
  if(!name || input["app.name"]!=="Game Well") throw Error("Unexpected locale "+locale);
  const data={...input};
  for(const [key, text] of Object.entries(input)){
    if(typeof text!=="string" || !text.includes("Game Well") || key==="loading.file")continue;
    let value=text;
    if(locale==="ru" && key!=="app.name"){
      value=value.replace("По Game Well","По залам «Колодца игр»")
        .replace("из Game Well","из «Колодца игр»").replaceAll("Game Well","«Колодец игр»");
    }
    if(locale==="es" && key!=="app.name"){
      value=value.replace("a Game Well","al Pozo de Juegos")
        .replace("de Game Well","del Pozo de Juegos")
        .replace("Abriendo Game Well","Abriendo el Pozo de Juegos")
        .replace("mostrar Game Well","mostrar el Pozo de Juegos").replace("explorar Game Well","explorar el Pozo de Juegos");
    }
    if(locale==="ja"||locale.startsWith("zh-")){
      value=value.replace(/ *Game Well */g,"Game Well");
    }
    if(locale==="ko")value=value.replace("Game Well이에요","게임 우물이에요");
    data[key]=value.replaceAll("Game Well",name);
  }
  if(locale==="es")data["gw.enterWell"]="Entrar en el {name}";
  if(locale==="ru")data["gw.enterWell"]="Войти в «{name}»";
  data["gw.floorOrder"]={
    en:"Games by different teachers", "zh-TW":"不同老師的遊戲", es:"Juegos de varios docentes",
    ru:"Игры разных учителей", vi:"Trò chơi từ các giáo viên", th:"เกมจากคุณครูหลายคน",
    "ms-MY":"Permainan pelbagai guru", ko:"여러 선생님의 게임", ja:"いろいろな先生のゲーム",
    "zh-Hans":"不同老师的游戏"
  }[locale];
  data["gw.siteRank"]={
    en:"Plays on Teachers.games", "zh-TW":"Teachers.games 遊玩次數", es:"Partidas en Teachers.games",
    ru:"Запуски на Teachers.games", vi:"Lượt chơi trên Teachers.games", th:"จำนวนครั้งที่เล่นบน Teachers.games",
    "ms-MY":"Jumlah main di Teachers.games", ko:"Teachers.games 플레이 수", ja:"Teachers.games でのプレイ数",
    "zh-Hans":"Teachers.games 游玩次数"
  }[locale];
  const [single,plural,teams,early]={
    en:["Placeholder game","Placeholder games","Team quiz","English · Very early learners"],
    "zh-TW":["備用遊戲","備用遊戲","團隊問答","英語 · 幼兒啟蒙"],
    "zh-Hans":["备用游戏","备用游戏","团队问答","英语 · 幼儿启蒙"],
    es:["Juego de reserva","Juegos de reserva","Concurso por equipos","Inglés · Primeros pasos"],
    ru:["Резервная игра","Резервные игры","Командная викторина","Английский · Для самых маленьких"],
    vi:["Trò chơi dự phòng","Trò chơi dự phòng","Đố vui theo đội","Tiếng Anh · Trẻ mới làm quen"],
    th:["เกมสำรอง","เกมสำรอง","ตอบคำถามเป็นทีม","ภาษาอังกฤษ · เด็กปฐมวัย"],
    "ms-MY":["Permainan sementara","Permainan sementara","Kuiz berpasukan","Bahasa Inggeris · Peringkat awal"],
    ko:["예비 게임","예비 게임","팀 퀴즈","영어 · 유아 입문"],
    ja:["予備のゲーム","予備のゲーム","チームクイズ","英語 · はじめての幼児向け"]
  }[locale];
  Object.assign(data,{"gw.placeholder":single,"gw.placeholders":plural,"gw.teamQuiz":teams,"gw.earlyEnglish":early});
  return Object.assign(data,fieldLabels(locale),farmLabels(locale));
}
