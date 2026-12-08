// Bosbos Cat Finder Frontend App

const MONITORED_SHELTERS = [
  "MEOW Foundation",
  "Calgary Humane Society",
  "City of Calgary Animal Services",
  "Cochrane & Area Humane Society",
  "Alberta Animal Rescue Crew Society (AARCS)",
  "Pawsitive Match Rescue Foundation",
  "Animal Rescue Foundation (ARF) Alberta",
  "Feline Rescue Foundation of Alberta (FRFA)",
  "Furball Force Animal Rescue",
  "Calgary Animal Rescue Society (CARS)",
  "Tails to Tell Animal Rescue Shelter",
  "Heaven Can Wait Animal Rescue Foundation",
  "Happy Cat Sanctuary Society of Alberta",
  "Wild Rose Humane Society",
  "Bow Valley SPCA"
];

const CLOUD_SYNC_URL = "https://api.restful-api.dev/objects/ff808181a09d98f701a1e0ce608e33ed";
const FALLBACK_PHOTO = "https://images.unsplash.com/photo-1514888286974-6c03e2ca1dba?auto=format&fit=crop&w=600&q=80";
const ULTIMATE_FALLBACK_SVG = "data:image/svg+xml;charset=UTF-8," + encodeURIComponent(
  "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 600 450'>" +
  "<rect width='600' height='450' fill='#fff1f2'/>" +
  "<circle cx='300' cy='210' r='90' fill='#ffe4e6'/>" +
  "<text x='300' y='230' text-anchor='middle' font-size='88'>🐱</text>" +
  "<text x='300' y='340' text-anchor='middle' font-family='sans-serif' font-size='22' font-weight='700' fill='#9f1239'>Photo temporarily unavailable</text>" +
  "</svg>"
);

let allCats = [];
let localFavorites = readJsonStorage("bosbos_favorites", []);
let globalLikes = readJsonStorage("bosbos_community_likes", {});
let catVoters = readJsonStorage("bosbos_cat_voters", {});
let seenIds = readJsonStorage("bosbos_seen_ids", []);

let activeTab = "all";
let activeSort = "newest";
let selectedShelter = "all";
let maxAge = 20;
let searchQuery = "";

let cloudSyncTimeout = null;
let toastTimer = null;
let activeModalCatId = null;
let lastFocusedElement = null;
let db = null;

// Track current photo index, failed photo URLs, local->remote mapping, and touch swipe state
const catPhotoIndices = {};
const brokenPhotoUrls = new Set();
const localToRemoteUrl = new Map();
const touchStartX = {};
const touchStartY = {};
let modalTouchStartX = null;
let modalTouchStartY = null;

// ============================================================================
// Initialization
// ============================================================================

document.addEventListener("DOMContentLoaded", async () => {
  initFirebase();
  syncControlDefaults();
  await loadCats();
  setupEventListeners();
  populateShelterDropdown();
  updateMyPicksCount();
  checkUrlParamsForVotes();
  updateUnseenBanner();
  render();
  await syncFromCloud();
  startCloudPolling();
});

function readJsonStorage(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    if (!raw) return fallback;
    const parsed = JSON.parse(raw);
    return parsed ?? fallback;
  } catch (err) {
    return fallback;
  }
}

function syncControlDefaults() {
  const sortEl = document.getElementById("sort-select");
  if (sortEl) sortEl.value = activeSort;

  const sliderEl = document.getElementById("age-slider");
  const ageDisplayEl = document.getElementById("age-val");
  if (sliderEl) sliderEl.value = String(maxAge);
  if (ageDisplayEl) ageDisplayEl.textContent = `${maxAge} wks`;

  const voterInput = document.getElementById("voter-name-input");
  if (voterInput) {
    voterInput.value = localStorage.getItem("bosbos_voter_name") || "";
  }
}

// ============================================================================
// Formatting, Escaping & Score Helpers
// ============================================================================

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function safeUrl(url, fallback = "#") {
  const raw = String(url || "").trim();
  if (/^https?:\/\//i.test(raw)) return raw;
  if (/^data\/photos\/[a-z0-9_.-]+\.jpg$/i.test(raw)) return raw;
  if (raw === ULTIMATE_FALLBACK_SVG || /^data:image\/svg\+xml;/i.test(raw)) return raw;
  return fallback;
}

function parseUtcTimestamp(raw) {
  if (!raw) return NaN;
  const str = String(raw).trim();
  if (!str) return NaN;
  const hasTz = /Z$|[+-]\d{2}:?\d{2}$/i.test(str);
  return Date.parse(hasTz ? str : `${str}Z`);
}

function parseFirstSeenMs(cat) {
  const ts = parseUtcTimestamp(cat && cat.first_seen);
  return Number.isNaN(ts) ? 0 : ts;
}

function formatCentralDateTime(raw) {
  const ts = parseUtcTimestamp(raw);
  if (Number.isNaN(ts)) return raw ? String(raw) : "Unknown";
  try {
    return new Intl.DateTimeFormat("en-US", {
      timeZone: "America/Chicago",
      month: "short",
      day: "numeric",
      year: "numeric",
      hour: "numeric",
      minute: "2-digit",
      hour12: true,
      timeZoneName: "short"
    }).format(new Date(ts));
  } catch (err) {
    return new Date(ts).toLocaleString();
  }
}

function formatCentralShortDate(raw) {
  const ts = parseUtcTimestamp(raw);
  if (Number.isNaN(ts)) return "";
  try {
    return new Intl.DateTimeFormat("en-US", {
      timeZone: "America/Chicago",
      month: "short",
      day: "numeric"
    }).format(new Date(ts));
  } catch (err) {
    return "";
  }
}

function formatRelativeAgo(raw) {
  const ts = parseUtcTimestamp(raw);
  if (Number.isNaN(ts)) return "recently";
  const diffMs = Math.max(0, Date.now() - ts);
  const mins = Math.floor(diffMs / 60000);
  if (mins < 2) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days === 1) return "1d ago";
  if (days < 14) return `${days}d ago`;
  const weeks = Math.floor(days / 7);
  return `${weeks}w ago`;
}

function formatAddedFreshness(firstSeen) {
  if (!firstSeen) return "Recently listed";
  const rel = formatRelativeAgo(firstSeen);
  const shortDate = formatCentralShortDate(firstSeen);
  const prefix = rel === "just now" ? "Added just now" : `Added ${rel}`;
  return shortDate ? `${prefix} • ${shortDate}` : prefix;
}

function isNew24h(cat) {
  if (cat && cat.is_new_today) return true;
  const ts = parseUtcTimestamp(cat && cat.first_seen);
  if (Number.isNaN(ts)) return false;
  const diff = Date.now() - ts;
  return diff >= -3600000 && diff <= 24 * 60 * 60 * 1000;
}

function isAddedThisWeek(cat) {
  if (isNew24h(cat)) return true;
  const ts = parseUtcTimestamp(cat && cat.first_seen);
  if (Number.isNaN(ts)) return false;
  const diff = Date.now() - ts;
  return diff >= -3600000 && diff <= 7 * 24 * 60 * 60 * 1000;
}

function isPendingAdoption(cat) {
  return String((cat && cat.personality) || "").toLowerCase().includes("pending");
}

function getScoreBreakdown(cat) {
  if (cat && cat.score_breakdown && typeof cat.score_breakdown === "object") {
    const sb = cat.score_breakdown;
    return {
      youth: Math.min(40, Math.max(0, Number(sb.age_points) || 0)),
      coat: Math.min(40, Math.max(0, Number(sb.color_points) || 0)),
      temperament: Math.min(20, Math.max(0, Number(sb.cute_points) || 0))
    };
  }

  const weeks = Number(cat && cat.age_weeks);
  let youth = 25;
  if (!Number.isNaN(weeks) && weeks > 0) {
    if (weeks <= 9.0) youth = 40;
    else if (weeks <= 12.0) youth = 36;
    else if (weeks <= 15.0) youth = 30;
    else if (weeks <= 18.0) youth = 25;
    else youth = 20;
  }

  const colorText = String((cat && cat.color_category) || "").toLowerCase();
  let coat = 10;
  if (
    colorText.includes("bright") ||
    colorText.includes("white") ||
    colorText.includes("cream") ||
    colorText.includes("point")
  ) {
    coat = 40;
  } else if (
    colorText.includes("pastel") ||
    colorText.includes("calico") ||
    colorText.includes("light")
  ) {
    coat = 30;
  }

  const totalScore = Number(cat && cat.bosbos_score);
  let temperament;
  if (!Number.isNaN(totalScore) && totalScore > 0) {
    const inferred = totalScore - youth - coat;
    if (inferred >= 10 && inferred <= 20) {
      temperament = inferred;
    } else {
      temperament = Math.max(0, Math.min(20, totalScore - youth - coat));
    }
  } else {
    const tagCount = Array.isArray(cat && cat.cute_tags) ? cat.cute_tags.length : 0;
    temperament = Math.min(20, 10 + tagCount * 2);
  }

  return { youth, coat, temperament };
}

function showToast(message) {
  const toastEl = document.getElementById("toast-notification");
  if (!toastEl) return;
  toastEl.textContent = message;
  toastEl.classList.add("show");
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    toastEl.classList.remove("show");
  }, 3600);
}

async function copyTextToClipboard(text) {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }
  const textarea = document.createElement("textarea");
  textarea.value = text;
  textarea.setAttribute("readonly", "");
  textarea.style.position = "fixed";
  textarea.style.opacity = "0";
  document.body.appendChild(textarea);
  textarea.select();
  document.execCommand("copy");
  document.body.removeChild(textarea);
}

// ============================================================================
// Cloud Synchronization & Firebase
// ============================================================================

async function syncFromCloud() {
  try {
    const res = await fetch(CLOUD_SYNC_URL, { cache: "no-store" });
    if (!res.ok) return;
    const json = await res.json();
    if (json && json.data) {
      const cloudLikes = json.data.likes || {};
      const cloudVoters = json.data.voters || {};
      let hasChanges = false;

      Object.keys(cloudLikes).forEach(id => {
        const cVal = Number(cloudLikes[id]) || 0;
        const lVal = Number(globalLikes[id]) || 0;
        if (cVal > lVal) {
          globalLikes[id] = cVal;
          hasChanges = true;
        }
      });

      Object.keys(cloudVoters).forEach(id => {
        if (!catVoters[id]) catVoters[id] = [];
        (cloudVoters[id] || []).forEach(name => {
          if (!catVoters[id].includes(name)) {
            catVoters[id].push(name);
            hasChanges = true;
          }
        });
      });

      if (hasChanges) {
        localStorage.setItem("bosbos_community_likes", JSON.stringify(globalLikes));
        localStorage.setItem("bosbos_cat_voters", JSON.stringify(catVoters));
        render();
      }
      updateVotesCounter();
    }
  } catch (err) {
    console.warn("Cloud sync error (using local cache):", err);
  }
}

function pushToCloud() {
  updateVotesCounter();
  if (cloudSyncTimeout) clearTimeout(cloudSyncTimeout);
  cloudSyncTimeout = setTimeout(async () => {
    try {
      await fetch(CLOUD_SYNC_URL, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: "bosbos_community_likes_store",
          data: {
            likes: globalLikes,
            voters: catVoters,
            lastUpdated: Date.now()
          }
        })
      });
    } catch (err) {
      console.warn("Cloud push error:", err);
    }

    if (db) {
      try {
        db.ref("likes").set(globalLikes);
      } catch (e) {}
    }
  }, 350);
}

function updateVotesCounter() {
  const totalVotes = Object.values(globalLikes).reduce((sum, v) => sum + (Number(v) || 0), 0);
  const countEl = document.getElementById("community-votes-count");
  if (countEl) {
    countEl.textContent = String(totalVotes);
  }
}

function startCloudPolling() {
  setInterval(() => {
    if (!document.hidden) {
      syncFromCloud();
    }
  }, 10000);
}

function initFirebase() {
  try {
    if (window.FIREBASE_CONFIG && window.FIREBASE_CONFIG.projectId && window.firebase) {
      if (!firebase.apps.length) {
        firebase.initializeApp(window.FIREBASE_CONFIG);
      }
      db = firebase.database();
      db.ref("likes").on("value", (snapshot) => {
        const val = snapshot.val();
        if (val) {
          Object.keys(val).forEach(k => {
            globalLikes[k] = Math.max(globalLikes[k] || 0, val[k]);
          });
          updateVotesCounter();
          render();
        }
      });
    }
  } catch (err) {
    console.warn("Firebase initialization skipped, using cloud sync:", err);
  }
}

// ============================================================================
// URL-based Pick Sharing & Import
// ============================================================================

function checkUrlParamsForVotes() {
  try {
    const params = new URLSearchParams(window.location.search);
    const votesParam = params.get("votes") || params.get("picks") || params.get("likes");
    const voterName = params.get("by") || params.get("friend") || params.get("from");

    if (!votesParam) return;

    const catIds = votesParam.split(",").map(id => id.trim()).filter(Boolean);
    const importedCatNames = [];
    let addedCount = 0;

    catIds.forEach(id => {
      const cat = allCats.find(c => c.id === id);
      if (cat) {
        importedCatNames.push(cat.name);
        globalLikes[id] = (globalLikes[id] || 0) + 1;
        addedCount++;

        if (voterName) {
          if (!catVoters[id]) catVoters[id] = [];
          if (!catVoters[id].includes(voterName)) {
            catVoters[id].push(voterName);
          }
        }
      }
    });

    if (addedCount > 0) {
      localStorage.setItem("bosbos_community_likes", JSON.stringify(globalLikes));
      localStorage.setItem("bosbos_cat_voters", JSON.stringify(catVoters));

      const bannerEl = document.getElementById("friend-picks-banner");
      if (bannerEl) {
        const sender = voterName ? `<strong>${escapeHtml(voterName)}</strong>` : "A friend";
        bannerEl.innerHTML = `
          <div class="friend-banner-content">
            <span class="friend-banner-icon" aria-hidden="true">🎉</span>
            <div>
              <strong>Friend Votes Imported!</strong><br />
              ${sender} shared their favorite picks: <strong>${escapeHtml(importedCatNames.join(", "))}</strong>. Their votes have been added to the community total.
            </div>
          </div>
          <button type="button" class="friend-banner-close" aria-label="Dismiss imported votes banner">&times;</button>
        `;
        bannerEl.hidden = false;
        const closeBtn = bannerEl.querySelector(".friend-banner-close");
        if (closeBtn) {
          closeBtn.addEventListener("click", () => {
            bannerEl.hidden = true;
          });
        }
      }

      pushToCloud();

      const cleanUrl = window.location.pathname;
      window.history.replaceState({}, document.title, cleanUrl);
    }
  } catch (err) {
    console.warn("Failed checking url votes:", err);
  }
}

// ============================================================================
// Data Loading & Unseen Tracking
// ============================================================================

async function loadCats() {
  try {
    const res = await fetch(`data/cats.json?t=${Date.now()}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();

    allCats = (data.cats || []).filter(c => !c.status || c.status === "active");

    localToRemoteUrl.clear();
    allCats.forEach(c => {
      if (!(c.id in catPhotoIndices)) {
        catPhotoIndices[c.id] = 0;
      }
      if (Array.isArray(c.local_images) && Array.isArray(c.images)) {
        c.local_images.forEach((localUrl, idx) => {
          const remoteUrl = c.images[idx];
          if (localUrl && remoteUrl && localUrl !== remoteUrl) {
            localToRemoteUrl.set(localUrl, remoteUrl);
          }
        });
      }
    });

    const totalEl = document.getElementById("total-cats-count");
    if (totalEl) totalEl.textContent = String(allCats.length);

    const new24hCount = allCats.filter(isNew24h).length;
    const newEl = document.getElementById("new-today-count");
    if (newEl) newEl.textContent = String(new24hCount);

    const weekCount = allCats.filter(isAddedThisWeek).length;
    const weekEl = document.getElementById("new-week-count");
    if (weekEl) weekEl.textContent = String(weekCount);

    const monitoredSet = new Set([
      ...MONITORED_SHELTERS,
      ...allCats.map(c => c.shelter).filter(Boolean)
    ]);
    const sheltersMonitoredEl = document.getElementById("shelters-monitored-count");
    if (sheltersMonitoredEl) {
      sheltersMonitoredEl.textContent = `${monitoredSet.size} Live`;
    }

    const updatedEl = document.getElementById("last-updated");
    if (updatedEl) {
      if (data.updated_at_central) {
        updatedEl.textContent = data.updated_at_central;
        updatedEl.title = "Central Time (America/Chicago)";
      } else if (data.updated_at) {
        updatedEl.textContent = formatCentralDateTime(data.updated_at);
        updatedEl.title = "Central Time (America/Chicago)";
      } else if (data.updated_at_calgary) {
        updatedEl.textContent = data.updated_at_calgary;
      }
    }

    updateVotesCounter();
  } catch (err) {
    console.error("Failed to load cats data:", err);
    showToast("Could not refresh kitten shortlist. Please reload the page.");
  }
}

function getUnseenCats() {
  const seenSet = new Set(Array.isArray(seenIds) ? seenIds : []);
  return allCats.filter(c => !seenSet.has(c.id));
}

function updateUnseenBanner() {
  const unseenCats = getUnseenCats();
  const unseenCountEl = document.getElementById("unseen-tab-count");
  if (unseenCountEl) {
    unseenCountEl.textContent = String(unseenCats.length);
  }

  const bannerEl = document.getElementById("unseen-banner");
  const titleEl = document.getElementById("unseen-banner-title");
  const subEl = document.getElementById("unseen-banner-sub");
  if (!bannerEl || !titleEl || !subEl) return;

  if (unseenCats.length === 0) {
    bannerEl.hidden = true;
    return;
  }

  const hasSeenHistory = localStorage.getItem("bosbos_seen_ids") !== null;
  const noun = unseenCats.length === 1 ? "kitten" : "kittens";
  titleEl.textContent = hasSeenHistory
    ? `${unseenCats.length} new ${noun} added since your last visit`
    : `${unseenCats.length} unseen ${noun} ready to review`;

  const previewNames = unseenCats.slice(0, 4).map(c => c.name).join(", ");
  const overflow = unseenCats.length > 4 ? ` +${unseenCats.length - 4} more` : "";
  subEl.textContent = `Fresh matches: ${previewNames}${overflow}`;
  bannerEl.hidden = false;
}

function showOnlyUnseen() {
  setActiveTab("unseen");
  render();
}

function markAllSeen() {
  const merged = new Set(Array.isArray(seenIds) ? seenIds : []);
  allCats.forEach(c => {
    if (c.id) merged.add(c.id);
  });
  seenIds = Array.from(merged);
  localStorage.setItem("bosbos_seen_ids", JSON.stringify(seenIds));
  updateUnseenBanner();
  if (activeTab === "unseen") {
    setActiveTab("all");
  }
  render();
  showToast("All current kittens marked as seen.");
}

function populateShelterDropdown() {
  const shelterEl = document.getElementById("shelter-select");
  if (!shelterEl) return;

  const countsByShelter = {};
  allCats.forEach(c => {
    if (c.shelter) {
      countsByShelter[c.shelter] = (countsByShelter[c.shelter] || 0) + 1;
    }
  });

  const shelters = Array.from(
    new Set([...MONITORED_SHELTERS, ...Object.keys(countsByShelter)])
  );

  shelterEl.innerHTML =
    `<option value="all">All ${shelters.length} Monitored Shelters (${allCats.length} matches)</option>` +
    shelters
      .map(s => {
        const count = countsByShelter[s] || 0;
        return `<option value="${escapeHtml(s)}">${escapeHtml(s)} (${count})</option>`;
      })
      .join("");

  if (shelters.includes(selectedShelter)) {
    shelterEl.value = selectedShelter;
  } else {
    selectedShelter = "all";
    shelterEl.value = "all";
  }
}

// ============================================================================
// Event Listeners & Safe Delegation
// ============================================================================

function setActiveTab(tabKey) {
  activeTab = tabKey;
  document.querySelectorAll(".tab-btn").forEach(btn => {
    const isMatch = btn.dataset.tab === tabKey;
    btn.classList.toggle("active", isMatch);
    btn.setAttribute("aria-selected", isMatch ? "true" : "false");
  });
}

function resetFilters() {
  searchQuery = "";
  selectedShelter = "all";
  maxAge = 20;
  setActiveTab("all");

  const searchEl = document.getElementById("search-input");
  if (searchEl) searchEl.value = "";

  const shelterEl = document.getElementById("shelter-select");
  if (shelterEl) shelterEl.value = "all";

  const sliderEl = document.getElementById("age-slider");
  const ageDisplayEl = document.getElementById("age-val");
  if (sliderEl) sliderEl.value = "20";
  if (ageDisplayEl) ageDisplayEl.textContent = "20 wks";

  render();
}

function setupEventListeners() {
  const searchEl = document.getElementById("search-input");
  if (searchEl) {
    searchEl.addEventListener("input", (e) => {
      searchQuery = e.target.value.toLowerCase().trim();
      render();
    });
  }

  const shelterEl = document.getElementById("shelter-select");
  if (shelterEl) {
    shelterEl.addEventListener("change", (e) => {
      selectedShelter = e.target.value;
      render();
    });
  }

  const sortEl = document.getElementById("sort-select");
  if (sortEl) {
    sortEl.addEventListener("change", (e) => {
      activeSort = e.target.value;
      render();
    });
  }

  document.querySelectorAll(".tab-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      setActiveTab(btn.dataset.tab || "all");
      render();
    });
  });

  const sliderEl = document.getElementById("age-slider");
  const ageDisplayEl = document.getElementById("age-val");
  if (sliderEl) {
    sliderEl.addEventListener("input", (e) => {
      maxAge = parseFloat(e.target.value);
      if (ageDisplayEl) ageDisplayEl.textContent = `${maxAge} wks`;
      render();
    });
  }

  const resetBtn = document.getElementById("reset-filters-btn");
  if (resetBtn) {
    resetBtn.addEventListener("click", resetFilters);
  }

  const showUnseenBtn = document.getElementById("show-unseen-btn");
  if (showUnseenBtn) {
    showUnseenBtn.addEventListener("click", showOnlyUnseen);
  }

  const markSeenBtn = document.getElementById("mark-seen-btn");
  if (markSeenBtn) {
    markSeenBtn.addEventListener("click", markAllSeen);
  }

  const voterInput = document.getElementById("voter-name-input");
  if (voterInput) {
    voterInput.addEventListener("input", (e) => {
      const cleaned = e.target.value.trim();
      if (cleaned) {
        localStorage.setItem("bosbos_voter_name", cleaned);
      } else {
        localStorage.removeItem("bosbos_voter_name");
      }
    });
  }

  const shareBtn = document.getElementById("share-btn");
  if (shareBtn) {
    shareBtn.addEventListener("click", shareGeneralLink);
  }

  const sharePicksBtn = document.getElementById("share-picks-btn");
  if (sharePicksBtn) {
    sharePicksBtn.addEventListener("click", shareMyPicks);
  }

  // Card grid click & touch swipe delegation
  const gridEl = document.getElementById("cats-grid");
  if (gridEl) {
    gridEl.addEventListener("click", (e) => {
      const actionEl = e.target.closest("[data-action]");
      if (!actionEl) return;

      const action = actionEl.dataset.action;
      const catId = actionEl.dataset.catId;

      if (action === "reset-filters") {
        resetFilters();
        return;
      }

      if (!catId) return;

      if (action === "prev-photo") {
        e.preventDefault();
        e.stopPropagation();
        changePhoto(catId, -1);
      } else if (action === "next-photo") {
        e.preventDefault();
        e.stopPropagation();
        changePhoto(catId, 1);
      } else if (action === "set-photo") {
        e.preventDefault();
        e.stopPropagation();
        setPhoto(catId, Number(actionEl.dataset.photoIndex));
      } else if (action === "like") {
        toggleLike(catId);
      } else if (action === "details") {
        const cat = allCats.find(c => c.id === catId);
        if (cat) openModal(cat);
      }
    });

    gridEl.addEventListener("touchstart", (e) => {
      if (e.target.closest(".carousel-btn, .carousel-dot")) return;
      const wrap = e.target.closest(".card-image-wrap[data-cat-id]");
      if (!wrap || !e.touches || e.touches.length === 0) return;
      const catId = wrap.dataset.catId;
      touchStartX[catId] = e.touches[0].clientX;
      touchStartY[catId] = e.touches[0].clientY;
    }, { passive: true });

    gridEl.addEventListener("touchend", (e) => {
      const wrap = e.target.closest(".card-image-wrap[data-cat-id]");
      if (!wrap || !e.changedTouches || e.changedTouches.length === 0) return;
      const catId = wrap.dataset.catId;
      if (touchStartX[catId] === undefined) return;

      const deltaX = e.changedTouches[0].clientX - touchStartX[catId];
      const deltaY = e.changedTouches[0].clientY - touchStartY[catId];

      if (Math.abs(deltaX) > Math.abs(deltaY) && Math.abs(deltaX) > 35) {
        changePhoto(catId, deltaX < 0 ? 1 : -1);
      }

      delete touchStartX[catId];
      delete touchStartY[catId];
    }, { passive: true });

    gridEl.addEventListener("error", (e) => {
      const img = e.target;
      if (!img || img.tagName !== "IMG") return;
      const wrap = img.closest(".card-image-wrap[data-cat-id]");
      handleCatImageError(img, wrap ? wrap.dataset.catId : null, false);
    }, true);
  }

  // Modal controls & keyboard accessibility
  const modalClose = document.getElementById("modal-close");
  const modalOverlay = document.getElementById("modal-overlay");
  const modalBody = document.getElementById("modal-body");

  if (modalClose) {
    modalClose.addEventListener("click", closeModal);
  }
  if (modalOverlay) {
    modalOverlay.addEventListener("click", (e) => {
      if (e.target === modalOverlay) closeModal();
    });
  }
  if (modalBody) {
    modalBody.addEventListener("click", (e) => {
      const actionEl = e.target.closest("[data-action]");
      if (!actionEl || !activeModalCatId) return;
      const action = actionEl.dataset.action;
      if (action === "modal-prev-photo") {
        changeModalPhoto(activeModalCatId, -1);
      } else if (action === "modal-next-photo") {
        changeModalPhoto(activeModalCatId, 1);
      } else if (action === "modal-set-photo") {
        setModalPhoto(activeModalCatId, Number(actionEl.dataset.photoIndex));
      }
    });

    modalBody.addEventListener("touchstart", (e) => {
      if (e.target.closest(".carousel-btn, .carousel-dot")) return;
      if (!e.target.closest(".modal-gallery") || !e.touches || e.touches.length === 0) return;
      modalTouchStartX = e.touches[0].clientX;
      modalTouchStartY = e.touches[0].clientY;
    }, { passive: true });

    modalBody.addEventListener("touchend", (e) => {
      if (modalTouchStartX === null || !e.changedTouches || e.changedTouches.length === 0) return;
      const deltaX = e.changedTouches[0].clientX - modalTouchStartX;
      const deltaY = e.changedTouches[0].clientY - modalTouchStartY;

      if (activeModalCatId && Math.abs(deltaX) > Math.abs(deltaY) && Math.abs(deltaX) > 35) {
        changeModalPhoto(activeModalCatId, deltaX < 0 ? 1 : -1);
      }

      modalTouchStartX = null;
      modalTouchStartY = null;
    }, { passive: true });

    modalBody.addEventListener("error", (e) => {
      const img = e.target;
      if (!img || img.tagName !== "IMG") return;
      handleCatImageError(img, activeModalCatId, true);
    }, true);
  }

  document.addEventListener("keydown", (e) => {
    if (!modalOverlay || !modalOverlay.classList.contains("active")) return;
    if (e.key === "Escape") {
      e.preventDefault();
      closeModal();
    } else if (e.key === "ArrowLeft" && activeModalCatId) {
      e.preventDefault();
      changeModalPhoto(activeModalCatId, -1);
    } else if (e.key === "ArrowRight" && activeModalCatId) {
      e.preventDefault();
      changeModalPhoto(activeModalCatId, 1);
    }
  });
}

// ============================================================================
// Photo Navigation & Modal
// ============================================================================

function getCatPhotos(cat) {
  if (cat && Array.isArray(cat.local_images) && cat.local_images.length > 0) {
    return cat.local_images.map(url => safeUrl(url, FALLBACK_PHOTO));
  }
  if (cat && Array.isArray(cat.images) && cat.images.length > 0) {
    return cat.images.map(url => safeUrl(url, FALLBACK_PHOTO));
  }
  return [safeUrl(cat && cat.image_url, FALLBACK_PHOTO)];
}

function preloadAdjacentPhotos(photos, currentIdx) {
  if (!Array.isArray(photos) || photos.length <= 1) return;
  const nextIdx = (currentIdx + 1) % photos.length;
  const prevIdx = (currentIdx - 1 + photos.length) % photos.length;
  [nextIdx, prevIdx].forEach((idx) => {
    const url = photos[idx];
    if (!url || brokenPhotoUrls.has(url) || url === FALLBACK_PHOTO || url === ULTIMATE_FALLBACK_SVG) return;
    const preloader = new Image();
    preloader.referrerPolicy = "no-referrer";
    preloader.src = url;
  });
}

function handleCatImageError(img, catId, isModal) {
  const attrSrc = img.getAttribute("src") || "";
  const currentSrc = img.currentSrc || attrSrc;

  if (attrSrc === ULTIMATE_FALLBACK_SVG) return;

  if (attrSrc && attrSrc !== FALLBACK_PHOTO) {
    brokenPhotoUrls.add(attrSrc);
  }
  if (currentSrc && currentSrc !== FALLBACK_PHOTO) {
    brokenPhotoUrls.add(currentSrc);
  }

  // 1. If a local mirrored photo failed, fall back to its original remote URL
  const mappedRemote = localToRemoteUrl.get(attrSrc) || localToRemoteUrl.get(currentSrc);
  if (mappedRemote && !brokenPhotoUrls.has(mappedRemote)) {
    img.referrerPolicy = "no-referrer";
    img.src = safeUrl(mappedRemote, ULTIMATE_FALLBACK_SVG);
    return;
  }

  // 2. Try another unfailed photo of the same cat (local or remote)
  if (catId) {
    const cat = allCats.find(c => c.id === catId);
    if (cat) {
      const photos = getCatPhotos(cat);
      const workingIdx = photos.findIndex(u => u && u !== attrSrc && u !== currentSrc && !brokenPhotoUrls.has(u));
      if (workingIdx !== -1) {
        catPhotoIndices[catId] = workingIdx;
        if (isModal) {
          syncModalPhotoDisplay(catId, workingIdx, photos);
        }
        updateCardPhotoDisplay(cat, workingIdx, photos);
        return;
      }

      if (Array.isArray(cat.images)) {
        const remoteAlt = cat.images.find(u => u && u !== attrSrc && u !== currentSrc && !brokenPhotoUrls.has(u));
        if (remoteAlt) {
          img.referrerPolicy = "no-referrer";
          img.src = safeUrl(remoteAlt, ULTIMATE_FALLBACK_SVG);
          return;
        }
      }
    }
  }

  // 3. Try network fallback photo once
  if (attrSrc !== FALLBACK_PHOTO && !brokenPhotoUrls.has(FALLBACK_PHOTO) && !img.dataset.fallbackApplied) {
    img.dataset.fallbackApplied = "1";
    img.referrerPolicy = "no-referrer";
    img.src = FALLBACK_PHOTO;
    return;
  }

  // 4. Zero-network inline SVG fallback so a broken icon never appears
  img.dataset.fallbackApplied = "1";
  img.src = ULTIMATE_FALLBACK_SVG;
}

function changePhoto(catId, delta) {
  const cat = allCats.find(c => c.id === catId);
  if (!cat) return;

  const photos = getCatPhotos(cat);
  if (photos.length <= 1) return;

  let currentIdx = catPhotoIndices[catId] || 0;
  currentIdx = (currentIdx + delta + photos.length) % photos.length;
  catPhotoIndices[catId] = currentIdx;

  updateCardPhotoDisplay(cat, currentIdx, photos);
}

function setPhoto(catId, targetIdx) {
  const cat = allCats.find(c => c.id === catId);
  if (!cat) return;

  const photos = getCatPhotos(cat);
  if (targetIdx < 0 || targetIdx >= photos.length) return;

  catPhotoIndices[catId] = targetIdx;
  updateCardPhotoDisplay(cat, targetIdx, photos);
}

function updateCardPhotoDisplay(cat, currentIdx, photos) {
  const card = document.getElementById(`card-${cat.id}`);
  if (!card) return;

  const imgEl = card.querySelector(".card-image");
  if (imgEl) {
    delete imgEl.dataset.fallbackApplied;
    imgEl.referrerPolicy = "no-referrer";
    imgEl.loading = "eager";
    imgEl.src = photos[currentIdx];
  }

  preloadAdjacentPhotos(photos, currentIdx);

  const counterEl = document.getElementById(`counter-${cat.id}`);
  if (counterEl) {
    counterEl.textContent = `${currentIdx + 1} / ${photos.length}`;
  }

  card.querySelectorAll(".carousel-dot").forEach((dot, idx) => {
    dot.classList.toggle("active", idx === currentIdx);
  });
}

function syncModalPhotoDisplay(catId, idx, photos) {
  const mImg = document.getElementById(`modal-img-${catId}`);
  if (mImg) {
    delete mImg.dataset.fallbackApplied;
    mImg.referrerPolicy = "no-referrer";
    mImg.src = photos[idx];
  }

  preloadAdjacentPhotos(photos, idx);

  const mCounter = document.getElementById(`modal-counter-${catId}`);
  if (mCounter) mCounter.textContent = `${idx + 1} / ${photos.length}`;

  const modalBody = document.getElementById("modal-body");
  if (modalBody) {
    modalBody.querySelectorAll(".carousel-dot").forEach((dot, dotIdx) => {
      dot.classList.toggle("active", dotIdx === idx);
    });
  }
}

function changeModalPhoto(catId, delta) {
  const cat = allCats.find(c => c.id === catId);
  if (!cat) return;
  const photos = getCatPhotos(cat);
  if (photos.length <= 1) return;

  let cur = catPhotoIndices[catId] || 0;
  cur = (cur + delta + photos.length) % photos.length;
  catPhotoIndices[catId] = cur;

  syncModalPhotoDisplay(catId, cur, photos);
  updateCardPhotoDisplay(cat, cur, photos);
}

function setModalPhoto(catId, targetIdx) {
  const cat = allCats.find(c => c.id === catId);
  if (!cat) return;
  const photos = getCatPhotos(cat);
  if (targetIdx < 0 || targetIdx >= photos.length) return;

  catPhotoIndices[catId] = targetIdx;
  syncModalPhotoDisplay(catId, targetIdx, photos);
  updateCardPhotoDisplay(cat, targetIdx, photos);
}

window.changeModalPhoto = changeModalPhoto;
window.setModalPhoto = setModalPhoto;

function openModal(cat) {
  const modalOverlay = document.getElementById("modal-overlay");
  const modalTitle = document.getElementById("modal-title");
  const modalBody = document.getElementById("modal-body");
  const modalClose = document.getElementById("modal-close");
  if (!modalOverlay || !modalTitle || !modalBody) return;

  lastFocusedElement = document.activeElement;
  activeModalCatId = cat.id;

  const photos = getCatPhotos(cat);
  const modalPhotoIdx = catPhotoIndices[cat.id] || 0;
  preloadAdjacentPhotos(photos, modalPhotoIdx);
  const breakdown = getScoreBreakdown(cat);
  const firstSpotted = formatCentralDateTime(cat.first_seen);
  const lastVerified = formatCentralDateTime(cat.last_seen);
  const ageWeeksText = cat.age_weeks ? ` (~${cat.age_weeks} wks)` : "";
  const statusText = cat.personality || "Available for Adoption";

  const galleryHtml = `
    <div class="modal-gallery">
      <img id="modal-img-${escapeHtml(cat.id)}" class="modal-gallery-img" src="${escapeHtml(photos[modalPhotoIdx])}" alt="${escapeHtml(cat.name)}" referrerpolicy="no-referrer" />
      <div class="badge-photo-count">
        <span aria-hidden="true">📷</span>
        <span id="modal-counter-${escapeHtml(cat.id)}">${modalPhotoIdx + 1} / ${photos.length}</span>
      </div>
      ${photos.length > 1 ? `
        <button type="button" class="carousel-btn carousel-prev" data-action="modal-prev-photo" aria-label="Previous photo">‹</button>
        <button type="button" class="carousel-btn carousel-next" data-action="modal-next-photo" aria-label="Next photo">›</button>
        <div class="carousel-dots">
          ${photos.map((_, i) => `
            <button type="button" class="carousel-dot ${i === modalPhotoIdx ? "active" : ""}" data-action="modal-set-photo" data-photo-index="${i}" aria-label="Photo ${i + 1}"></button>
          `).join("")}
        </div>
      ` : ""}
    </div>
  `;

  modalTitle.textContent = `${cat.name} — ${cat.shelter}`;
  modalBody.innerHTML = `
    ${galleryHtml}

    <section class="modal-score-section" aria-label="Bosbos Score Breakdown">
      <div class="modal-score-header">
        <span class="modal-score-heading">Bosbos Score Breakdown</span>
        <span class="modal-score-total">${escapeHtml(cat.bosbos_score)} / 100</span>
      </div>
      <div class="score-bars-grid">
        <div class="score-bar-row">
          <div class="score-bar-header">
            <span>Youth (&le; 20 wks)</span>
            <span>${breakdown.youth} / 40</span>
          </div>
          <div class="score-bar-track">
            <div class="score-bar-fill fill-youth" data-bar-pct="${Math.round((breakdown.youth / 40) * 100)}"></div>
          </div>
        </div>
        <div class="score-bar-row">
          <div class="score-bar-header">
            <span>Coat &amp; Palette</span>
            <span>${breakdown.coat} / 40</span>
          </div>
          <div class="score-bar-track">
            <div class="score-bar-fill fill-coat" data-bar-pct="${Math.round((breakdown.coat / 40) * 100)}"></div>
          </div>
        </div>
        <div class="score-bar-row">
          <div class="score-bar-header">
            <span>Temperament &amp; Cute Traits</span>
            <span>${breakdown.temperament} / 20</span>
          </div>
          <div class="score-bar-track">
            <div class="score-bar-fill fill-temperament" data-bar-pct="${Math.round((breakdown.temperament / 20) * 100)}"></div>
          </div>
        </div>
      </div>
    </section>

    <div class="modal-meta-grid">
      <div class="modal-meta-card">
        <span class="modal-meta-label">Age</span>
        <span class="modal-meta-value">${escapeHtml(cat.age_str || "Kitten")}${escapeHtml(ageWeeksText)}</span>
      </div>
      <div class="modal-meta-card">
        <span class="modal-meta-label">Sex</span>
        <span class="modal-meta-value">${escapeHtml(cat.sex || "Female")}</span>
      </div>
      <div class="modal-meta-card">
        <span class="modal-meta-label">Breed</span>
        <span class="modal-meta-value">${escapeHtml(cat.breed || "Rescue Mix")}</span>
      </div>
      <div class="modal-meta-card">
        <span class="modal-meta-label">Color Palette</span>
        <span class="modal-meta-value">${escapeHtml(cat.color_category || "Standard")}</span>
      </div>
      <div class="modal-meta-card">
        <span class="modal-meta-label">Status</span>
        <span class="modal-meta-value">${escapeHtml(statusText)}</span>
      </div>
      <div class="modal-meta-card">
        <span class="modal-meta-label">Shelter Phone</span>
        <span class="modal-meta-value">${escapeHtml(cat.shelter_phone || "See shelter website")}</span>
      </div>
      <div class="modal-meta-card">
        <span class="modal-meta-label">Shelter Location</span>
        <span class="modal-meta-value">${escapeHtml(cat.shelter_location || "Calgary, AB")}</span>
      </div>
    </div>

    <div class="modal-timestamps">
      <div class="modal-meta-card">
        <span class="modal-meta-label">First Spotted</span>
        <span class="modal-meta-value">${escapeHtml(firstSpotted)}</span>
      </div>
      <div class="modal-meta-card">
        <span class="modal-meta-label">Last Verified</span>
        <span class="modal-meta-value">${escapeHtml(lastVerified)}</span>
      </div>
    </div>

    <div class="modal-bio-box">
      <span class="modal-bio-title">Bio &amp; Personality</span>
      <p>${escapeHtml(cat.bio || "Gentle and lovely kitten ready for meeting and adoption.")}</p>
    </div>

    <a href="${escapeHtml(safeUrl(cat.adoption_url))}" target="_blank" rel="noopener noreferrer" class="btn-adopt modal-adopt-btn">
      Apply to Adopt ${escapeHtml(cat.name)} on Shelter Website ↗
    </a>
  `;

  modalBody.querySelectorAll(".score-bar-fill[data-bar-pct]").forEach(bar => {
    bar.style.width = `${bar.dataset.barPct}%`;
  });

  modalOverlay.classList.add("active");
  modalOverlay.setAttribute("aria-hidden", "false");
  if (modalClose) modalClose.focus();
}

function closeModal() {
  const modalOverlay = document.getElementById("modal-overlay");
  if (!modalOverlay) return;
  modalOverlay.classList.remove("active");
  modalOverlay.setAttribute("aria-hidden", "true");
  activeModalCatId = null;
  if (lastFocusedElement && typeof lastFocusedElement.focus === "function") {
    lastFocusedElement.focus();
  }
  lastFocusedElement = null;
}

// ============================================================================
// Friend Voting & Sharing (Toast Notifications, No alert())
// ============================================================================

function toggleLike(catId) {
  const isCurrentlyFav = localFavorites.includes(catId);
  const currentLikes = Number(globalLikes[catId]) || 0;
  const voterInput = document.getElementById("voter-name-input");
  const voterName = (voterInput ? voterInput.value : localStorage.getItem("bosbos_voter_name") || "").trim();

  if (voterName) {
    localStorage.setItem("bosbos_voter_name", voterName);
  }

  if (isCurrentlyFav) {
    localFavorites = localFavorites.filter(id => id !== catId);
    globalLikes[catId] = Math.max(0, currentLikes - 1);
    if (voterName && catVoters[catId]) {
      catVoters[catId] = catVoters[catId].filter(n => n !== voterName);
    }
  } else {
    localFavorites.push(catId);
    globalLikes[catId] = currentLikes + 1;

    if (voterName) {
      if (!catVoters[catId]) catVoters[catId] = [];
      if (!catVoters[catId].includes(voterName)) {
        catVoters[catId].push(voterName);
      }
    }
  }

  localStorage.setItem("bosbos_favorites", JSON.stringify(localFavorites));
  localStorage.setItem("bosbos_community_likes", JSON.stringify(globalLikes));
  localStorage.setItem("bosbos_cat_voters", JSON.stringify(catVoters));

  updateMyPicksCount();
  pushToCloud();
  render();
}

function updateMyPicksCount() {
  const countEl = document.getElementById("my-picks-count");
  if (countEl) countEl.textContent = String(localFavorites.length);
}

async function shareMyPicks() {
  if (localFavorites.length === 0) {
    showToast("Tap the heart on at least one kitten first, then tap Send My Picks.");
    return;
  }

  const voterInput = document.getElementById("voter-name-input");
  const voterName = (voterInput ? voterInput.value : localStorage.getItem("bosbos_voter_name") || "").trim();
  if (voterName) {
    localStorage.setItem("bosbos_voter_name", voterName);
  }

  const base = window.location.origin + window.location.pathname;
  const shareUrl = `${base}?picks=${localFavorites.join(",")}${voterName ? `&by=${encodeURIComponent(voterName)}` : ""}`;

  const shareData = {
    title: "My favorite kittens for Bosbos!",
    text: `Hey! I voted for ${localFavorites.length} kitten${localFavorites.length > 1 ? "s" : ""} on the Bosbos adoption shortlist. Check out my picks here: ${shareUrl}`,
    url: shareUrl
  };

  if (navigator.share) {
    try {
      await navigator.share(shareData);
      return;
    } catch (err) {
      if (err && err.name === "AbortError") return;
    }
  }

  try {
    await copyTextToClipboard(shareUrl);
    showToast(`Copied link with ${localFavorites.length} favorite pick${localFavorites.length > 1 ? "s" : ""} to clipboard!`);
  } catch (err) {
    showToast("Unable to copy automatically — copy the URL from your address bar.");
  }
}

async function shareGeneralLink() {
  const base = window.location.origin + window.location.pathname;
  const shareData = {
    title: "Help me find Bosbos!",
    text: "Check out the daily shortlisted kittens across 15 Calgary & area shelters and vote for your favorites!",
    url: base
  };

  if (navigator.share) {
    try {
      await navigator.share(shareData);
      return;
    } catch (err) {
      if (err && err.name === "AbortError") return;
    }
  }

  try {
    await copyTextToClipboard(base);
    showToast("Shortlist link copied to clipboard! Share it with friends to vote.");
  } catch (err) {
    showToast("Unable to copy automatically — share the page URL from your browser.");
  }
}

// ============================================================================
// Filtering, Sorting & Rendering
// ============================================================================

function updateFilterSummary(filteredCount) {
  const summaryEl = document.getElementById("results-summary");
  if (summaryEl) {
    const noun = filteredCount === 1 ? "match" : "matches";
    summaryEl.textContent = `Showing ${filteredCount} of ${allCats.length} ${noun}`;
  }

  const hasActiveFilters =
    activeTab !== "all" ||
    selectedShelter !== "all" ||
    maxAge < 20 ||
    searchQuery !== "";

  const resetBtn = document.getElementById("reset-filters-btn");
  if (resetBtn) {
    resetBtn.hidden = !hasActiveFilters;
  }
}

function render() {
  const gridEl = document.getElementById("cats-grid");
  if (!gridEl) return;

  const seenSet = new Set(Array.isArray(seenIds) ? seenIds : []);

  // 1. Filter
  const filtered = allCats.filter(cat => {
    if (cat.status && cat.status !== "active") return false;
    if (selectedShelter !== "all" && cat.shelter !== selectedShelter) return false;
    if (cat.age_weeks && Number(cat.age_weeks) > maxAge) return false;

    if (searchQuery) {
      const matchText = [
        cat.name,
        cat.shelter,
        cat.breed,
        cat.bio,
        cat.color_category,
        cat.personality
      ].join(" ").toLowerCase();
      if (!matchText.includes(searchQuery)) return false;
    }

    const likesCount = globalLikes[cat.id] || 0;
    const isFav = localFavorites.includes(cat.id);
    const colorLower = String(cat.color_category || "").toLowerCase();

    if (activeTab === "liked" && likesCount <= 0) return false;
    if (activeTab === "favorites" && !isFav) return false;
    if (activeTab === "new" && !isNew24h(cat)) return false;
    if (activeTab === "week" && !isAddedThisWeek(cat)) return false;
    if (activeTab === "unseen" && seenSet.has(cat.id)) return false;
    if (
      activeTab === "white" &&
      !colorLower.includes("white") &&
      !colorLower.includes("cream") &&
      !colorLower.includes("point")
    ) {
      return false;
    }

    return true;
  });

  // 2. Sort
  filtered.sort((a, b) => {
    const likesA = globalLikes[a.id] || 0;
    const likesB = globalLikes[b.id] || 0;

    if (activeSort === "newest") {
      const timeDiff = parseFirstSeenMs(b) - parseFirstSeenMs(a);
      if (timeDiff !== 0) return timeDiff;
      return (b.bosbos_score || 0) - (a.bosbos_score || 0);
    }
    if (activeSort === "most_liked") {
      if (likesB !== likesA) return likesB - likesA;
      return (b.bosbos_score || 0) - (a.bosbos_score || 0);
    }
    if (activeSort === "score") {
      if ((b.bosbos_score || 0) !== (a.bosbos_score || 0)) {
        return (b.bosbos_score || 0) - (a.bosbos_score || 0);
      }
      return (a.age_weeks || 99) - (b.age_weeks || 99);
    }
    if (activeSort === "youngest") {
      if ((a.age_weeks || 99) !== (b.age_weeks || 99)) {
        return (a.age_weeks || 99) - (b.age_weeks || 99);
      }
      return (b.bosbos_score || 0) - (a.bosbos_score || 0);
    }
    return 0;
  });

  updateFilterSummary(filtered.length);

  // 3. Render Cards
  if (filtered.length === 0) {
    gridEl.innerHTML = `
      <div class="empty-state">
        <h3>No kittens matching current filters 🐾</h3>
        <p>Try clearing a filter, switching shelters, or increasing the max age slider.</p>
        <button type="button" class="btn-reset" data-action="reset-filters">Reset All Filters</button>
      </div>
    `;
    return;
  }

  gridEl.innerHTML = filtered.map(cat => {
    const likesCount = globalLikes[cat.id] || 0;
    const isLiked = localFavorites.includes(cat.id);
    const photos = getCatPhotos(cat);
    const curPhotoIdx = catPhotoIndices[cat.id] || 0;
    const currentPhotoUrl = photos[curPhotoIdx] || photos[0];
    const hasMultiplePhotos = photos.length > 1;

    const isNew = isNew24h(cat);
    const isUnseen = !seenSet.has(cat.id);
    const isPending = isPendingAdoption(cat);

    const statusBadgesHtml = [
      isNew
        ? '<span class="badge-new">NEW</span>'
        : isUnseen
          ? '<span class="badge-unseen">UNSEEN</span>'
          : "",
      isPending ? '<span class="badge-pending">⏳ Pending</span>' : ""
    ].filter(Boolean).join("");

    const cuteTagsHtml = (cat.cute_tags || [])
      .slice(0, 4)
      .map(tag => `<span class="cute-tag">✨ ${escapeHtml(tag)}</span>`)
      .join("");

    const voters = catVoters[cat.id] || [];
    const votersHtml = voters.length > 0
      ? `<div class="voters-tag" title="Voted by ${escapeHtml(voters.join(", "))}">👥 Liked by ${escapeHtml(voters.slice(0, 3).join(", "))}${voters.length > 3 ? ` +${voters.length - 3}` : ""}</div>`
      : "";

    const ageLabel = cat.age_weeks
      ? `~${Math.round(Number(cat.age_weeks))} wks`
      : (cat.age_str || "Kitten");

    const freshnessLine = formatAddedFreshness(cat.first_seen);
    const safeCatId = escapeHtml(cat.id);

    return `
      <article class="cat-card" id="card-${safeCatId}">
        <div class="card-image-wrap" data-cat-id="${safeCatId}">
          <img class="card-image" src="${escapeHtml(currentPhotoUrl)}" alt="${escapeHtml(cat.name)} at ${escapeHtml(cat.shelter)}" loading="lazy" referrerpolicy="no-referrer" />

          ${statusBadgesHtml ? `<div class="card-badges-left">${statusBadgesHtml}</div>` : ""}
          <span class="badge-score">⭐ ${escapeHtml(cat.bosbos_score)}% Match</span>

          <div class="badge-photo-count">
            <span aria-hidden="true">📷</span>
            <span id="counter-${safeCatId}">
              ${hasMultiplePhotos ? `${curPhotoIdx + 1} / ${photos.length}` : "1 photo"}
            </span>
          </div>

          ${hasMultiplePhotos ? `
            <button type="button" class="carousel-btn carousel-prev" data-action="prev-photo" data-cat-id="${safeCatId}" aria-label="Previous photo of ${escapeHtml(cat.name)}">‹</button>
            <button type="button" class="carousel-btn carousel-next" data-action="next-photo" data-cat-id="${safeCatId}" aria-label="Next photo of ${escapeHtml(cat.name)}">›</button>
            <div class="carousel-dots">
              ${photos.map((_, i) => `
                <button type="button" class="carousel-dot ${i === curPhotoIdx ? "active" : ""}" data-action="set-photo" data-cat-id="${safeCatId}" data-photo-index="${i}" aria-label="Show photo ${i + 1}"></button>
              `).join("")}
            </div>
          ` : ""}
        </div>

        <div class="card-content">
          <div class="card-header-row">
            <div class="card-title-group">
              <h2 class="cat-name">${escapeHtml(cat.name)}</h2>
              <p class="cat-freshness">${escapeHtml(freshnessLine)}</p>
              ${votersHtml}
            </div>
            <button type="button" class="like-btn ${isLiked ? "liked" : ""}" data-action="like" data-cat-id="${safeCatId}" aria-pressed="${isLiked ? "true" : "false"}" aria-label="Vote for ${escapeHtml(cat.name)}">
              <span aria-hidden="true">${isLiked ? "❤️" : "🤍"}</span>
              <span id="likes-count-${safeCatId}">${likesCount}</span>
            </button>
          </div>

          <div class="info-pills">
            <span class="pill pill-age">🍼 ${escapeHtml(ageLabel)}</span>
            <span class="pill pill-shelter">🏠 ${escapeHtml(cat.shelter)}</span>
            <span class="pill pill-palette">🎨 ${escapeHtml(cat.color_category || "Standard")}</span>
          </div>

          <p class="cat-bio">${escapeHtml(cat.bio || "Gentle and affectionate kitten available for adoption.")}</p>
          ${cuteTagsHtml ? `<div class="cute-tags">${cuteTagsHtml}</div>` : ""}

          <div class="card-actions">
            <button type="button" class="btn-details" data-action="details" data-cat-id="${safeCatId}">
              Details (${photos.length} ${photos.length === 1 ? "photo" : "photos"})
            </button>
            <a href="${escapeHtml(safeUrl(cat.adoption_url))}" target="_blank" rel="noopener noreferrer" class="btn-adopt">
              Meet / Apply ↗
            </a>
          </div>
        </div>
      </article>
    `;
  }).join("");
}
