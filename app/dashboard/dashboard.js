"use strict";
const $ = id => document.getElementById(id);
const esc = s => String(s).replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;");
const label = s => esc(s.replaceAll("_"," ").replace(/^./, c=>c.toUpperCase()));
const titles = {overview:"Sprint overview", risks:"Delivery risks", workload:"Team workload", reviews:"Approval center", jira:"Jira project"};
let health, issues = {}, page = 0, view, busy = false;

async function api(path, options = {}) {
  const response = await fetch("/demo/" + path, {cache:"no-store", redirect:"error", ...options});
  const data = await response.json();
  if (!response.ok) throw Error(typeof data.detail === "string" ? data.detail : "Check the request details.");
  return data;
}

function navigate() {
  const hash = location.hash.slice(1);
  view = Object.hasOwn(titles, hash) ? hash : "overview";
  document.querySelector("h1").textContent = titles[view];
  for (const key of Object.keys(titles)) $(key).hidden = key !== view;
  $("risks").hidden = !["overview","risks"].includes(view);
  const jira = view === "jira";
  $("refresh").hidden = view === "reviews" || jira;
  $("notice").hidden = jira;
  $("context").hidden = jira;
  document.querySelector(".badge").textContent = jira ? "Synced Jira" : "Synthetic data";
  $("workspace").textContent = jira ? "Jira · Read only" : "Engineering · Demo workspace";
  if (!jira) disconnectJira();
  document.querySelectorAll("nav a").forEach(a => {
    if (a.hash === "#" + view) a.setAttribute("aria-current","page");
    else a.removeAttribute("aria-current");
  });
  if (view !== "reviews") signOut();
  resetFilters();
  window.scrollTo(0,0);
}

function overview(plan) {
  const {total,completed,score,findings,risk_counts} = health;
  const high = findings.filter(f=>f.severity==="high").length;
  const groups = [
    ["Completed",completed,"#088676"],["High risk",high,"#dc5766"],
    ["Medium risk",findings.length-high,"#e7a33e"],
    ["Other open",total-completed-findings.length,"#8da9c4"]
  ];
  const metrics = [
    ["Sprint health",score + " / 100","Based on each issue’s highest risk","#088676"],
    ["Completed",completed + " / " + total,Math.round(completed/total*100) + "% of sprint scope","#527dcb"],
    ["At risk",findings.length,high + " high · " + (findings.length-high) + " medium","#dc5766"],
    ["Proposed moves",plan.moves.length,"Before review · no Jira changes","#9471ca"]
  ];
  $("metrics").replaceChildren(...metrics.map(([name,value,hint,color])=>{
    const card = document.createElement("article");
    card.style.setProperty("--accent",color);
    card.innerHTML = name + "<b>" + value + "</b><p>" + hint + "</p>";
    return card;
  }));
  $("distribution").innerHTML = '<div class="ring"><div><b>'+total+'</b>Issues</div></div><div class="legend"></div>';
  let start = 0;
  const stops = groups.map(([name,n,color])=>{
    const row = document.createElement("div");
    row.innerHTML = "<span><i></i>"+name+"</span><b>"+n+"</b>";
    row.querySelector("i").style.background = color;
    document.querySelector(".legend").append(row);
    const end = start + n/total*100;
    const stop = color+" "+start+"% "+end+"%";
    start = end;
    return stop;
  });
  document.querySelector(".ring").style.background = "conic-gradient("+stops.join(",")+")";
  const categories = Object.entries(risk_counts).sort((a,b)=>b[1]-a[1]);
  $("category").replaceChildren(new Option("All risks",""), ...categories.map(([k])=>new Option(label(k),k)));
  $("bars").replaceChildren(...categories.slice(0,5).map(([code,count])=>{
    const button = document.createElement("button");
    button.className = "bar";
    button.innerHTML = "<span>"+label(code)+"</span><span><i></i></span><b>"+count+"</b>";
    const bar = button.querySelector("i");
    bar.style.width = count/categories[0][1]*100+"%";
    bar.style.background = ["overdue","blocked","blocks_work","unassigned"].includes(code) ? "#dc5766" : "#527dcb";
    button.onclick = ()=>{
      resetFilters();
      $("category").value = code;
      showIssues();
      $("risks").scrollIntoView();
    };
    return button;
  }));
}

function resetFilters() {
  $("search").value = $("category").value = $("severity").value = "";
  page = 0;
  showIssues();
}
function showIssues() {
  if (!health) return;
  const term = $("search").value.trim().toLowerCase();
  const rows = health.findings.filter(f=>
    (!$("severity").value || f.severity===$("severity").value) &&
    (!$("category").value || f.risks.some(r=>r.code===$("category").value)) &&
    [f.issue_key,issues[f.issue_key],f.owner || "Unassigned"].join(" ").toLowerCase().includes(term));
  const start = page*8;
  $("riskTitle").textContent = "Flagged issues ("+rows.length+")";
  $("findings").innerHTML = rows.slice(start,start+8).map(f=>
    '<details class="entry"><summary><b>'+esc(f.issue_key)+'</b><span>'+esc(issues[f.issue_key])+
    '</span><span class="optional">'+esc(f.status)+'</span><span class="optional">'+esc(f.owner || "Unassigned")+
    '</span><span class="'+f.severity+'">'+label(f.severity)+'</span></summary>'+
    '<p>'+esc(f.status)+" · "+esc(f.owner || "Unassigned")+'</p>'+
    f.risks.map(r=>"<p><b>"+label(r.code)+" · "+esc(r.evidence)+"</b><br>"+esc(r.next_action)+"</p>").join("")+
    '<div class="advice" role="status"></div></details>').join("") || "<p>No issues match these filters.</p>";
  $("findings").querySelectorAll("details").forEach((entry,index)=>{
    entry.ontoggle = async ()=>{
      const panel = entry.querySelector(".advice");
      if (!entry.open || panel.childElementCount) return;
      panel.textContent = "Checking ticket analysis…";
      try {
        const result = await api("issues/"+encodeURIComponent(rows[start+index].issue_key)+"/analysis");
        const {risk,impact,next_action,question} = result.advice;
        const ai = result.source === "codex";
        const title = ai ? "Codex suggestion" : "Rule-based guidance";
        const owner = result.proposed_owner ? " · "+esc(result.proposed_owner) : "";
        panel.innerHTML = "<b>"+title+" · "+label(risk)+"</b>"+
          (ai ? "<p>"+esc(impact)+" "+esc(next_action)+"</p>" : "")+
          "<p>"+esc(question)+"</p><small>Ownership · "+label(result.decision)+owner+
          " · "+label(result.confidence)+" confidence</small>";
      } catch {
        panel.textContent = "Analysis unavailable. Reopen this issue to retry.";
      }
    };
  });
  $("range").textContent = rows.length ? (start+1)+"–"+Math.min(start+8,rows.length)+" of "+rows.length : "0 results";
  $("prev").disabled = !page;
  $("next").disabled = start+8>=rows.length;
}

const transfer = m => m.issue_key+" · "+(m.current_owner || "Unassigned")+" → "+m.proposed_owner;
const evidence = m => label(m.reason)+" · "+label(m.confidence)+" confidence · Score "+m.score+" · "+
  Object.entries(m.evidence).map(([name,value])=>label(name)+" "+(value>0?"+":"")+value).join(", ");

function workload(plan) {
  $("capacity").innerHTML = "<table><thead><tr><th>Engineer</th><th>WIP / limit</th><th>Projected WIP</th><th>Points / capacity</th><th>Projected points</th></tr></thead><tbody>"+
    Object.entries(plan.before).map(([owner,b])=>{
      const a = plan.projected[owner];
      return "<tr><td>"+esc(owner)+'</td><td><span class="'+(b.wip>b.wip_limit?"high":"")+'">'+b.wip+" / "+b.wip_limit+
        "</span></td><td>"+a.wip+'</td><td><progress aria-label="Current points" max="'+b.capacity+'" value="'+b.points+'"></progress>'+
        b.points+" / "+b.capacity+"</td><td>"+a.points+"</td></tr>";
    }).join("")+"</tbody></table>";
  $("moves").innerHTML = plan.moves.map(m=>'<div class="entry"><b>'+esc(transfer(m))+"</b><p>"+evidence(m)+"</p></div>").join("");
}

async function refresh() {
  $("refresh").disabled = true;
  $("notice").textContent = "Loading sprint…";
  try {
    const [report,plan,data] = await Promise.all([api("sprint/health"),api("balance"),api("issues?scope=active&limit=100")]);
    issues = Object.fromEntries(data.issues.map(i=>[i.key,i.summary]));
    health = report;
    $("context").textContent = "ENG / SPRINT "+health.sprint_id+" · "+health.as_of.slice(0,10);
    overview(plan);
    workload(plan);
    resetFilters();
    $("notice").textContent = "";
  } catch {
    $("notice").textContent = "Sprint data unavailable. Use Refresh to retry.";
  } finally {
    $("refresh").disabled = false;
  }
}
for (const id of ["search","severity","category"]) $(id).oninput = ()=>{page=0;showIssues();};
$("next").onclick = ()=>{page++;showIssues();};
$("prev").onclick = ()=>{page--;showIssues();};
$("refresh").onclick = refresh;

let credential = "", selected, generation = 0;
function signOut() {
  generation++;
  credential = $("token").value = $("message").textContent = "";
  $("inbox").replaceChildren();
  $("confirm").close();
  selected = null;
}
function reviewPath() {
  const id = $("run").value.trim();
  if (!/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(id)) throw Error("Enter a valid saved run UUID.");
  return "runs/"+id+"/reviews";
}

async function reviewTask(task) {
  if (busy) return;
  busy = true;
  const version = generation;
  $("message").textContent = "Working…";
  $("openReview").querySelectorAll("button:not(#clear),input").forEach(el=>el.disabled=true);
  try {
    await task(version);
  } catch (error) {
    if (version === generation) $("message").textContent = error.message;
  } finally {
    busy = false;
    $("openReview").querySelectorAll("button,input").forEach(el=>el.disabled=false);
  }
}

async function loadInbox(version) {
  if (!credential) throw Error("Enter a reviewer token.");
  $("inbox").replaceChildren();
  const data = await api(reviewPath(), {headers:{Authorization:"Bearer "+credential}});
  if (version !== generation) return;
  $("message").textContent = data.pending.length+" pending · "+data.history.length+" reviewed";
  for (const move of data.pending) {
    const row = document.createElement("div");
    row.className = "row entry";
    row.innerHTML = "<div><b>"+esc(transfer(move))+"</b><p>"+evidence(move)+"</p></div><button>Review</button>";
    row.querySelector("button").onclick = ()=>{
      selected = move;
      $("proposal").textContent = transfer(move);
      $("evidence").textContent = evidence(move);
      $("reason").value = "";
      $("confirm").showModal();
    };
    $("inbox").append(row);
  }
  $("inbox").insertAdjacentHTML("beforeend","<h2>Decision history</h2>"+data.history.map(event=>
    '<div class="entry"><b>'+esc(transfer(event))+" · "+label(event.decision)+"</b><p>"+esc(event.actor)+" · "+
    esc(event.decided_at)+"</p>"+esc(event.reason)+"</div>").join(""));
}
$("run").value = localStorage.getItem("demoRun") || "";
$("run").oninput = signOut;
$("clear").onclick = signOut;
$("create").onclick = ()=>{
  if (busy) return;
  const token = $("token").value.trim() || credential;
  signOut();
  reviewTask(async version=>{
    if (!token) throw Error("Enter an approver token to save a run.");
    const run = await api("runs",{method:"POST",headers:{Authorization:"Bearer "+token}});
    if (version !== generation) return;
    credential = token;
    $("run").value = run.id;
    localStorage.setItem("demoRun",run.id);
    $("message").textContent = run.status==="completed" ? "Run saved. Open the inbox to review it." : "Run incomplete. Check workflow status.";
  });
};
$("openReview").onsubmit = event=>{
  event.preventDefault();
  credential = $("token").value.trim() || credential;
  $("token").value = "";
  reviewTask(loadInbox);
};
$("cancel").onclick = ()=>$("confirm").close();
$("decision").onsubmit = event=>{
  event.preventDefault();
  const reason = $("reason").value.trim();
  if (!reason) return $("reason").focus();
  const {issue_key,current_owner,proposed_owner} = selected;
  const decision = event.submitter.value;
  $("confirm").close();
  $("inbox").replaceChildren();
  reviewTask(async version=>{
    await api(reviewPath()+"/"+encodeURIComponent(issue_key),{
      method:"POST",headers:{"Content-Type":"application/json",Authorization:"Bearer "+credential},
      body:JSON.stringify({current_owner,proposed_owner,decision,reason})
    });
    if (version === generation) await loadInbox(version);
  });
};
let viewer = "", requestId = 0, offset = 0, query = "", filter = "";
const pageSize = 20;
function disconnectJira() {
  requestId++;
  viewer = query = filter = $("viewer").value = $("jiraSearch").value = "";
  offset = 0;
  $("project").hidden = true;
  $("connectJira").hidden = false;
  for (const id of ["tickets","statusChart","projectKey","syncTime","count","jiraStatus"]) $(id).replaceChildren();
  $("jiraMessage").textContent = "Use a dashboard viewer token. Keep your Atlassian API token in .env.";
}

async function loadProject() {
  const id = ++requestId;
  $("jiraMessage").textContent = "Reading synced issues…";
  $("back").disabled = $("forward").disabled = true;
  const params = new URLSearchParams({search:query,status:filter,offset,limit:pageSize});
  try {
    const response = await fetch("/jira/project?" + params, {
      headers:{Authorization:"Bearer " + viewer},cache:"no-store",redirect:"error"
    });
    const data = await response.json();
    if (id !== requestId) return;
    if (!response.ok) throw Error(typeof data.detail === "string" ? data.detail : "Project unavailable");
    $("connectJira").hidden = true;
    $("project").hidden = false;
    $("jiraMessage").textContent = "";
    const totals = Object.entries(data.statuses);
    const total = totals.reduce((n,entry)=>n+entry[1],0);
    $("projectKey").textContent = data.project+" · "+total+" issues · "+data.unassigned+" unassigned";
    $("syncTime").textContent = "Project-wide · Synced through "+new Date(data.synced_through).toLocaleString();
    $("jiraStatus").replaceChildren(new Option("All statuses",""), ...totals.map(([s])=>new Option(s,s)));
    $("jiraStatus").value = filter;
    $("statusChart").replaceChildren(...totals.map(([status,n])=>{
      const button = document.createElement("button");
      button.className = "bar";
      button.innerHTML = "<span></span><span><i></i></span><b></b>";
      button.firstChild.textContent = status;
      button.lastChild.textContent = n;
      const bar = button.querySelector("i");
      bar.style.background = "#08796c";
      bar.style.width = (100*n/total)+"%";
      button.onclick = ()=>{
        $("jiraStatus").value = status;
        $("filterJira").requestSubmit();
      };
      return button;
    }));
    $("tickets").replaceChildren(...data.issues.map(issue=>{
      const row = document.createElement("div");
      row.className = "entry";
      const title = document.createElement("strong");
      title.textContent = issue.issue_key+" · "+issue.summary;
      const meta = document.createElement("p");
      meta.textContent = [issue.status, issue.assigned?"Assigned":"Unassigned",
        issue.story_points === null ? "Unestimated" : issue.story_points+" points",
        new Date(issue.updated_at).toLocaleDateString()].join(" · ");
      row.append(title,meta);
      return row;
    }));
    $("count").textContent = data.issues.length ? (offset+1)+"–"+(offset+data.issues.length)+" of "+data.matches : "No matching issues";
    $("back").disabled = offset === 0;
    $("forward").disabled = offset+pageSize >= data.matches;
  } catch (error) {
    if (id !== requestId) return;
    disconnectJira();
    $("jiraMessage").textContent = error.message;
  }
}
$("connectJira").onsubmit = event=>{
  event.preventDefault();
  viewer = $("viewer").value.trim();
  $("viewer").value = "";
  loadProject();
};
$("filterJira").onsubmit = event=>{
  event.preventDefault();
  filter = $("jiraStatus").value;
  query = $("jiraSearch").value;
  offset = 0;
  loadProject();
};
$("back").onclick = ()=>{offset-=pageSize;loadProject();};
$("forward").onclick = ()=>{offset+=pageSize;loadProject();};
$("disconnect").onclick = disconnectJira;
disconnectJira();
window.onhashchange = navigate;
navigate();
refresh();
