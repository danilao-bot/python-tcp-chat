"""
web.py - Browser-based WhatsApp-style GUI for the multi-user TCP chat client.

Serves a local web interface using Python's built-in ThreadingHTTPServer.
Each browser tab opens its own raw TCP socket to src/server.py for text and
voice notes (TCP, reliable) and uses UDP for real-time voice calls via
src/voice.py (UDP relay on port 5001).
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import socket
import threading
import uuid
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from src.protocol import FrameBuffer, encode_message

HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover, interactive-widget=resizes-content" />
  <title>TCP Multi-User Chat</title>
  <style>
    :root { --app-height: 100dvh; }
    * { box-sizing: border-box; font-family: Segoe UI, system-ui, -apple-system, sans-serif; -webkit-tap-highlight-color: transparent; }
    html, body { margin: 0; padding: 0; width: 100%; height: 100%; overflow: hidden; overscroll-behavior: none; }
    body { background: #dadbd3; color: #111b21; height: var(--app-height); display: flex; flex-direction: column; align-items: center; }
    button, input { touch-action: manipulation; }

    .app-shell { width: 100%; max-width: 1480px; height: 100%; display: flex; flex-direction: column; min-height: 0; background: #f0f2f5; box-shadow: 0 2px 16px rgba(11,20,26,0.14); }

    .topbar { display: flex; flex-wrap: wrap; gap: 8px 12px; align-items: center; padding: 9px 16px; padding-top: max(9px, env(safe-area-inset-top)); background: #008069; color: #fff; flex-shrink: 0; box-shadow: 0 1px 3px rgba(0,0,0,0.12); z-index: 10; }
    .conn-fields { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; flex: 1 1 auto; min-width: 0; }
    .conn-adv { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
    .conn-main { display: flex; gap: 8px; align-items: center; }
    .topbar label { font-size: 12px; font-weight: 600; display: flex; align-items: center; gap: 6px; color: rgba(255,255,255,0.92); }
    .topbar input { padding: 6px 10px; border: none; border-radius: 7px; font-size: 13px; background: #fff; color: #111b21; min-width: 0; height: 34px; box-shadow: inset 0 1px 2px rgba(0,0,0,0.06); }
    .topbar input:disabled { background: rgba(255,255,255,0.82); color: #54656f; }
    .gear-btn { display: none; padding: 6px 10px; border: none; border-radius: 7px; background: rgba(255,255,255,0.2); color: #fff; font-size: 14px; cursor: pointer; }
    .btn { padding: 6px 14px; border: none; background: #25d366; color: #0b141a; border-radius: 7px; cursor: pointer; font-size: 13px; font-weight: 700; min-height: 34px; transition: filter 0.15s ease, opacity 0.15s ease; display: inline-flex; align-items: center; justify-content: center; gap: 5px; }
    .btn:hover:not(:disabled) { filter: brightness(0.95); }
    .btn:disabled { opacity: 0.5; cursor: not-allowed; }
    .btn.secondary { background: #e9edef; color: #111b21; font-weight: 600; }
    .btn.danger { background: #ef4444; color: #fff; }
    .btn.small { padding: 5px 12px; font-size: 12px; min-height: 30px; }
    .status { margin-left: auto; font-size: 12px; font-weight: 600; background: rgba(0,0,0,0.22); padding: 5px 12px; border-radius: 999px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: min(360px, 100%); flex-shrink: 1; }
    .status.ok { background: #25d366; color: #0b141a; }

    .app { flex: 1; display: grid; grid-template-columns: clamp(250px, 26vw, 320px) 1fr; min-height: 0; background: #f0f2f5; position: relative; }
    .sidebar { background: #fff; border-right: 1px solid #d1d7db; display: flex; flex-direction: column; min-height: 0; min-width: 0; }
    .sidebar-mobile-bar { display: none; align-items: center; justify-content: space-between; padding: 10px 14px; background: #008069; color: #fff; font-weight: 700; font-size: 15px; }
    .sidebar-section { padding: 12px 12px; border-bottom: 1px solid #e9edef; }
    .section-title { font-size: 11px; font-weight: 700; text-transform: uppercase; color: #008069; letter-spacing: 0.05em; margin-bottom: 8px; display: flex; justify-content: space-between; align-items: center; }
    .chat-list { overflow-y: auto; max-height: clamp(130px, 27vh, 230px); -webkit-overflow-scrolling: touch; scrollbar-width: thin; scrollbar-color: rgba(11,20,26,0.2) transparent; }
    .chat-list.users { flex: 1; max-height: none; }
    .chat-list::-webkit-scrollbar, .messages::-webkit-scrollbar { width: 6px; }
    .chat-list::-webkit-scrollbar-thumb, .messages::-webkit-scrollbar-thumb { background: rgba(11,20,26,0.18); border-radius: 999px; }
    .chat-list::-webkit-scrollbar-track, .messages::-webkit-scrollbar-track { background: transparent; }
    .list-empty { font-size: 12px; color: #8696a0; padding: 10px 6px; text-align: center; }
    .chat-item { display: flex; align-items: center; gap: 10px; padding: 9px 10px; border-radius: 8px; cursor: pointer; margin-bottom: 2px; min-height: 48px; transition: background 0.12s ease; }
    .chat-item:hover { background: #f5f6f6; }
    .chat-item.active { background: #e7fce3; }
    .avatar { width: 38px; height: 38px; border-radius: 50%; background: #00a884; color: #fff; font-weight: 700; font-size: 14px; display: flex; align-items: center; justify-content: center; flex-shrink: 0; }
    .avatar.group { background: #008069; }
    .avatar.dm { background: #53bdeb; }
    .chat-meta { flex: 1; min-width: 0; }
    .chat-name { font-size: 14px; font-weight: 600; color: #111b21; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .chat-sub { font-size: 12px; color: #667781; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .badge { background: #25d366; color: #fff; font-size: 11px; font-weight: 700; padding: 2px 7px; border-radius: 999px; flex-shrink: 0; }
    .row { display: flex; gap: 6px; margin-top: 8px; }
    .row input { flex: 1; padding: 7px 10px; border: 1px solid #d1d7db; border-radius: 8px; font-size: 13px; min-width: 0; outline: none; }
    .row input:focus { border-color: #00a884; }
    .row input:disabled { background: #f5f6f6; color: #8696a0; }

    .chat-pane { display: flex; flex-direction: column; min-height: 0; min-width: 0; background: #efeae2; }
    .chat-header { background: #f0f2f5; padding: 10px 16px; min-height: 58px; border-bottom: 1px solid #d1d7db; display: flex; align-items: center; gap: 12px; flex-shrink: 0; }
    .chat-header-info { flex: 1; min-width: 0; overflow: hidden; }
    .chat-header-info .chat-name { font-size: 15px; font-weight: 700; }
    .chat-header-info .chat-sub { font-size: 12px; color: #54656f; }
    .chat-header-actions { margin-left: auto; display: flex; gap: 6px; flex-shrink: 0; }
    .messages { flex: 1; overflow-y: auto; overflow-x: hidden; padding: 16px clamp(14px, 4vw, 48px); display: flex; flex-direction: column; gap: 8px; -webkit-overflow-scrolling: touch; background-color: #efeae2; background-image: radial-gradient(rgba(11,20,26,0.045) 1px, transparent 1px); background-size: 22px 22px; scrollbar-width: thin; scrollbar-color: rgba(11,20,26,0.2) transparent; }
    .empty-state { margin: auto; max-width: 340px; text-align: center; background: rgba(255,255,255,0.94); color: #54656f; padding: 18px 20px; border-radius: 12px; box-shadow: 0 1px 4px rgba(11,20,26,0.1); font-size: 13px; line-height: 1.55; }
    .empty-state strong { color: #008069; display: block; font-size: 15px; margin-bottom: 6px; }
    .bubble-row { display: flex; flex-direction: column; width: 100%; }
    .bubble-row.me { align-items: flex-end; }
    .bubble-row.them { align-items: flex-start; }
    .bubble { max-width: min(72%, 560px); padding: 8px 12px 6px; border-radius: 10px; box-shadow: 0 1px 1.5px rgba(11,20,26,0.13); position: relative; word-wrap: break-word; overflow-wrap: anywhere; font-size: 14px; line-height: 1.45; }
    .bubble-row.me .bubble { background: #d9fdd3; border-top-right-radius: 2px; }
    .bubble-row.them .bubble { background: #ffffff; border-top-left-radius: 2px; }
    .sender-name { font-size: 12px; font-weight: 700; color: #008069; margin-bottom: 3px; }
    .msg-text { white-space: pre-wrap; }
    .msg-footer { font-size: 11px; color: #667781; text-align: right; margin-top: 4px; display: flex; justify-content: flex-end; align-items: center; gap: 4px; }
    .sys-pill { align-self: center; background: rgba(255,255,255,0.92); color: #54656f; font-size: 12px; padding: 5px 12px; border-radius: 8px; box-shadow: 0 1px 2px rgba(11,20,26,0.08); margin: 4px 0; text-align: center; max-width: 90%; }
    .sys-pill.err { background: #fee2e2; color: #b91c1c; }

    .composer { background: #f0f2f5; padding: 10px 16px; padding-bottom: calc(10px + env(safe-area-inset-bottom)); display: flex; gap: 8px; align-items: center; border-top: 1px solid #d1d7db; flex-shrink: 0; }
    .composer input { flex: 1; min-width: 0; padding: 10px 15px; border: 1px solid transparent; border-radius: 22px; font-size: 14px; background: #fff; outline: none; color: #111b21; box-shadow: 0 1px 2px rgba(11,20,26,0.06); }
    .composer input:focus { border-color: rgba(0,168,132,0.45); box-shadow: 0 0 0 2px rgba(0,168,132,0.16); }
    .composer input:disabled { background: #e9edef; color: #667781; box-shadow: none; }
    .send-btn { padding: 10px 20px; border: none; border-radius: 22px; background: #00a884; color: #fff; font-weight: 700; font-size: 14px; cursor: pointer; flex-shrink: 0; min-height: 42px; transition: background 0.15s ease, opacity 0.15s ease; }
    .send-btn:hover:not(:disabled) { background: #008069; }
    .send-btn:disabled, .mic-btn:disabled { opacity: 0.45; cursor: not-allowed; }
    .mic-btn { width: 42px; height: 42px; border: none; border-radius: 50%; background: #e9edef; color: #54656f; cursor: pointer; display: flex; align-items: center; justify-content: center; flex-shrink: 0; transition: background 0.15s ease, color 0.15s ease; }
    .mic-btn:hover:not(:disabled) { background: #dce2e6; color: #111b21; }
    .mic-btn.recording { background: #ef4444; color: #fff; animation: pulse 1s infinite; }
    @keyframes pulse { 0%,100% { opacity:1; } 50% { opacity:0.6; } }
    .voice-bubble { display: flex; align-items: center; gap: 8px; padding: 2px 0; max-width: 100%; }
    .voice-icon { color: #008069; display: inline-flex; align-items: center; flex-shrink: 0; }
    .voice-bubble audio { width: min(260px, 42vw); max-width: 100%; height: 36px; }
    .voice-bubble .vn-label { font-size: 11px; color: #667781; }
    .call-modal { position: fixed; inset: 0; background: rgba(0,0,0,0.65); display: flex; align-items: center; justify-content: center; z-index: 999; padding: 16px; }
    .call-card { background: #111b21; color: #fff; border-radius: 16px; padding: 28px 24px; text-align: center; width: min(92vw, 340px); box-shadow: 0 12px 32px rgba(0,0,0,0.4); }
    .call-card .call-name { font-size: 22px; font-weight: 700; margin-bottom: 6px; word-break: break-word; }
    .call-card .call-status { font-size: 14px; color: #8696a0; margin-bottom: 24px; }
    .call-actions { display: flex; flex-wrap: wrap; gap: 12px; justify-content: center; align-items: center; }
    .call-actions button { min-width: 72px; height: 52px; padding: 0 18px; border: none; border-radius: 999px; font-size: 15px; font-weight: 700; color: #fff; cursor: pointer; }
    .call-actions .accept { background: #00a884; }
    .call-actions .reject { background: #ef4444; }
    .call-actions .mute { background: #374151; }
    .call-actions .mute.muted { background: #f59e0b; color: #111b21; }
    .call-actions .cam { background: #374151; }
    .call-actions .cam.off { background: #f59e0b; color: #111b21; }
    .call-card.video { width: min(96vw, 720px); padding: 16px; }
    .call-videos { display: none; position: relative; width: 100%; aspect-ratio: 4 / 3; max-height: 62vh; background: #000; border-radius: 12px; overflow: hidden; margin-bottom: 14px; }
    .call-card.video .call-videos { display: block; }
    .call-videos #remoteVideo { width: 100%; height: 100%; object-fit: cover; background: #000; }
    .call-videos #localVideo { position: absolute; right: 10px; bottom: 10px; width: 28%; max-width: 160px; aspect-ratio: 3 / 4; object-fit: cover; border-radius: 10px; border: 2px solid rgba(255,255,255,0.7); background: #1f2c34; transform: scaleX(-1); }
    .call-card.video .call-status { margin-bottom: 12px; }
    .rec-bar { display: none; flex: 1; min-width: 0; align-items: center; gap: 8px; background: #fee2e2; color: #991b1b; padding: 6px 10px 6px 12px; border-radius: 22px; font-size: 13px; font-weight: 600; min-height: 42px; }
    .rec-bar.active { display: flex; }
    .rec-dot { width: 10px; height: 10px; border-radius: 50%; background: #dc2626; animation: pulse 1s infinite; flex-shrink: 0; }
    .menu-btn { display: none; position: relative; padding: 7px 11px; border: 1px solid #d1d7db; background: #fff; color: #111b21; border-radius: 8px; font-size: 13px; font-weight: 600; cursor: pointer; flex-shrink: 0; min-height: 36px; }
    .menu-badge { position: absolute; top: -5px; right: -5px; background: #25d366; color: #fff; font-size: 10px; font-weight: 700; min-width: 16px; height: 16px; padding: 0 4px; border-radius: 999px; display: none; align-items: center; justify-content: center; }
    .menu-badge.show { display: inline-flex; }

    @media (max-width: 1024px) and (min-width: 769px) {
      .topbar { padding: 8px 12px; gap: 8px; }
      .topbar input { max-width: 120px; }
      #port { max-width: 68px; }
      .status { max-width: 240px; }
      .messages { padding: 14px 20px; }
      .bubble { max-width: 80%; }
    }

    @media (max-width: 768px) {
      .app-shell { box-shadow: none; }
      .topbar { padding: 8px 10px; padding-top: max(8px, env(safe-area-inset-top)); gap: 6px; }
      .conn-fields { width: 100%; gap: 6px; }
      .conn-adv { display: none; width: 100%; gap: 6px; }
      .conn-adv.open { display: flex; }
      .conn-adv label { flex: 1; min-width: 110px; }
      .conn-main { width: 100%; gap: 6px; }
      .conn-main label { flex: 1; min-width: 0; }
      .topbar label { font-size: 12px; }
      /* 16px font size prevents iOS Safari auto-zoom on focus */
      .topbar input, .row input, .composer input { font-size: 16px; }
      .topbar input { flex: 1; width: 100%; padding: 8px 10px; min-height: 38px; height: auto; }
      .gear-btn { display: inline-flex; align-items: center; justify-content: center; min-width: 38px; min-height: 38px; flex-shrink: 0; }
      .btn { min-height: 38px; padding: 8px 14px; font-size: 14px; }
      .status { width: 100%; margin-left: 0; text-align: center; font-size: 12px; padding: 4px 8px; max-width: 100%; }

      /* Compact single-row topbar once connected on phone */
      body.is-connected .topbar { flex-wrap: nowrap; padding: 6px 10px; padding-top: max(6px, env(safe-area-inset-top)); }
      body.is-connected .conn-fields { width: auto; flex-shrink: 0; flex: 0 0 auto; }
      body.is-connected .conn-adv,
      body.is-connected .conn-main label,
      body.is-connected .gear-btn { display: none !important; }
      body.is-connected .conn-main { width: auto; }
      body.is-connected #connBtn { min-height: 32px; padding: 5px 10px; font-size: 12px; }
      body.is-connected .status { width: auto; flex: 1; min-width: 0; text-align: left; order: -1; margin-right: 4px; }

      .app { grid-template-columns: 1fr; }
      .sidebar { position: absolute; inset: 0; z-index: 30; display: none; }
      .sidebar.open { display: flex; }
      .sidebar-mobile-bar { display: flex; }
      .menu-btn { display: inline-flex; align-items: center; gap: 4px; }
      .chat-header { padding: 8px 10px; gap: 8px; min-height: 52px; }
      .chat-header .avatar { width: 34px; height: 34px; font-size: 13px; }
      .messages { padding: 12px 10px; }
      .bubble { max-width: 86%; font-size: 15px; }
      .composer { padding: 8px 10px; padding-bottom: calc(8px + env(safe-area-inset-bottom)); gap: 6px; }
      .mic-btn { width: 44px; height: 44px; }
      .send-btn { min-height: 44px; padding: 0 16px; font-size: 15px; }
      .voice-bubble audio { width: min(220px, 62vw); }
    }
  </style>
</head>
<body>
  <div class="app-shell">
  <div class="topbar">
    <div class="conn-fields">
      <div id="connAdv" class="conn-adv">
        <label>Host <input id="host" value="127.0.0.1" size="13" autocomplete="off" /></label>
        <label>Port <input id="port" value="5000" size="5" inputmode="numeric" /></label>
      </div>
      <div class="conn-main">
        <label>User <input id="username" placeholder="Enter username" size="13" autocomplete="username" enterkeyhint="go" onkeydown="if(event.key==='Enter') toggleConnect()" /></label>
        <button id="gearBtn" class="gear-btn" type="button" title="Server host &amp; port" onclick="toggleAdvConn()">&#9881;</button>
        <button id="connBtn" class="btn" type="button" onclick="toggleConnect()">Connect</button>
      </div>
    </div>
    <span id="status" class="status">Disconnected</span>
  </div>

  <div class="app">
    <div class="sidebar">
      <div class="sidebar-mobile-bar">
        <span>Chats &amp; Groups</span>
        <button class="btn secondary small" type="button" onclick="toggleSidebar()">&#10005; Close</button>
      </div>
      <div class="sidebar-section">
        <div class="section-title">Groups</div>
        <div id="groupsList" class="chat-list"></div>
        <div class="row">
          <input id="newGroup" placeholder="Create new group..." enterkeyhint="done" onkeydown="if(event.key==='Enter') createGroup()" disabled />
          <button id="newGroupBtn" class="btn small" type="button" onclick="createGroup()" disabled>New</button>
        </div>
      </div>

      <div class="sidebar-section" style="flex:1; display:flex; flex-direction:column; min-height:0; border-bottom:none;">
        <div class="section-title">
          <span>Direct Chats (1-to-1 / 1-to-2)</span>
        </div>
        <div id="usersList" class="chat-list users"></div>
        <div class="row">
          <button id="multiDmBtn" class="btn secondary small" type="button" style="flex:1" onclick="startMultiDm()" disabled>Chat Selected (1-to-2+)</button>
        </div>
      </div>
    </div>

    <div class="chat-pane">
      <div class="chat-header">
        <button class="menu-btn" type="button" onclick="toggleSidebar()">Chats<span id="menuBadge" class="menu-badge"></span></button>
        <div id="headerAvatar" class="avatar group">#</div>
        <div class="chat-header-info">
          <div id="headerTitle" class="chat-name">#general</div>
          <div id="headerSub" class="chat-sub">Group chat</div>
        </div>
        <div id="headerActions" class="chat-header-actions"></div>
      </div>

      <div id="chatLog" class="messages"></div>

      <div class="composer">
        <button id="micBtn" class="mic-btn" type="button" title="Record voice note" aria-label="Record voice note" onclick="toggleRecording()" disabled>
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <rect x="9" y="2" width="6" height="12" rx="3"></rect>
            <path d="M5 10a7 7 0 0 0 14 0"></path>
            <line x1="12" y1="17" x2="12" y2="21"></line>
            <line x1="8" y1="21" x2="16" y2="21"></line>
          </svg>
        </button>
        <div id="recBar" class="rec-bar">
          <span class="rec-dot"></span>
          <span id="recTimer" style="white-space:nowrap;">0:00</span>
          <button class="btn secondary small" type="button" style="margin-left:auto" onclick="cancelRecording()">Cancel</button>
          <button class="btn small" type="button" onclick="stopAndSendRecording()">Send</button>
        </div>
        <input id="msgInput" placeholder="Connect to start chatting..." autocomplete="off" enterkeyhint="send" onkeydown="if(event.key==='Enter'){ event.preventDefault(); sendMsg(); }" disabled />
        <button id="sendBtn" class="send-btn" type="button" onclick="sendMsg()" disabled>Send</button>
      </div>
    </div>
  </div>
  </div>

  <audio id="remoteAudio" autoplay playsinline></audio>

  <!-- Voice / video call modal -->
  <div id="callModal" class="call-modal" style="display:none">
    <div class="call-card" id="callCard">
      <div class="call-videos">
        <video id="remoteVideo" autoplay playsinline></video>
        <video id="localVideo" autoplay playsinline muted></video>
      </div>
      <div id="callName" class="call-name">Unknown</div>
      <div id="callStatus" class="call-status">Incoming voice call...</div>
      <div class="call-actions">
        <button class="accept" id="acceptBtn" onclick="acceptCall()">Accept</button>
        <button class="mute" id="muteBtn" style="display:none" onclick="toggleMute()">Mute</button>
        <button class="cam" id="camBtn" style="display:none" onclick="toggleCamera()">Camera Off</button>
        <button class="reject" id="rejectBtn" onclick="rejectCall()">Decline</button>
      </div>
    </div>
  </div>

  <script>
    const params = new URLSearchParams(window.location.search);
    if (params.get("host")) document.getElementById("host").value = params.get("host");
    if (params.get("port")) document.getElementById("port").value = params.get("port");
    if (params.get("username")) document.getElementById("username").value = params.get("username");

    let sessionId = null;
    let myUsername = null;
    let lastUsername = null;
    let activeThread = "group:general";
    let groupsData = {};
    let usersData = [];
    let selectedUsers = new Set();
    let threads = { "group:general": [] };
    let unread = {};
    let pollTimer = null;
    let pollFailures = 0;

    // --- Voice Note Recording (Tap to record, Tap Send/Cancel, sent over TCP) ---
    let mediaRecorder = null;
    let audioChunks = [];
    let recMime = "audio/webm";
    let recInterval = null;
    let recSeconds = 0;
    let recCancelled = false;

    function pickAudioMime() {
      const candidates = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg"];
      for (const m of candidates) {
        if (window.MediaRecorder && MediaRecorder.isTypeSupported(m)) return m;
      }
      return "";
    }

    function setRecordingUi(active) {
      const mic = document.getElementById("micBtn");
      mic.classList.toggle("recording", active);
      mic.style.display = active ? "none" : "";
      document.getElementById("recBar").classList.toggle("active", active);
      document.getElementById("msgInput").style.display = active ? "none" : "";
      document.getElementById("sendBtn").style.display = active ? "none" : "";
    }

    function toggleRecording() {
      if (mediaRecorder && mediaRecorder.state === "recording") {
        stopAndSendRecording();
      } else {
        startRecording();
      }
    }

    async function startRecording() {
      if (!sessionId) {
        pushSystem("Connect to the server before recording a voice note.", true);
        return;
      }
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        pushSystem("Microphone API unavailable. Open over HTTPS.", true);
        return;
      }
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        audioChunks = [];
        recCancelled = false;
        recMime = pickAudioMime();
        mediaRecorder = recMime ? new MediaRecorder(stream, { mimeType: recMime }) : new MediaRecorder(stream);
        recMime = mediaRecorder.mimeType || recMime || "audio/webm";
        mediaRecorder.ondataavailable = e => { if (e.data && e.data.size > 0) audioChunks.push(e.data); };
        mediaRecorder.onstop = () => {
          stream.getTracks().forEach(t => t.stop());
          clearInterval(recInterval);
          setRecordingUi(false);
          if (!recCancelled) sendVoiceNote();
        };
        mediaRecorder.start(250);
        recSeconds = 0;
        document.getElementById("recTimer").textContent = "Recording 0:00";
        recInterval = setInterval(() => {
          recSeconds += 1;
          const m = Math.floor(recSeconds / 60);
          const s = String(recSeconds % 60).padStart(2, "0");
          document.getElementById("recTimer").textContent = `Recording ${m}:${s}`;
        }, 1000);
        setRecordingUi(true);
      } catch (err) {
        pushSystem("Microphone access denied: " + err.message, true);
      }
    }

    function stopAndSendRecording() {
      if (mediaRecorder && mediaRecorder.state === "recording") {
        mediaRecorder.stop();
      }
    }

    function cancelRecording() {
      recCancelled = true;
      if (mediaRecorder && mediaRecorder.state === "recording") {
        mediaRecorder.stop();
      } else {
        setRecordingUi(false);
      }
    }

    async function sendVoiceNote() {
      const blob = new Blob(audioChunks, { type: recMime });
      if (!blob.size) {
        pushSystem("Voice note was empty. Try speaking a bit longer.", true);
        return;
      }
      const reader = new FileReader();
      reader.onload = async () => {
        const b64 = reader.result.split(",")[1];
        const payload = { type: "voice_note", audio: b64, mime: recMime };
        if (activeThread.startsWith("dm:")) {
          payload.targets = activeThread.slice(3).split(",");
        } else {
          payload.group = activeThread.slice(6);
        }
        await sendFrame(payload);
      };
      reader.readAsDataURL(blob);
    }

    // --- Voice Call (WebRTC over UDP with TCP signaling) ---
    let peerConnection = null;
    let localCallStream = null;
    let pendingCallFrom = null;
    let activeCallTarget = null;
    let pendingIceCandidates = [];
    let callTimerInterval = null;
    let callSeconds = 0;
    let isMuted = false;
    let isCameraOff = false;
    let callIsVideo = false;   // true for a video call (camera + mic)
    // 480p keeps video smooth on mobile data and through the TURN relay.
    const VIDEO_CONSTRAINTS = { width: { ideal: 640 }, height: { ideal: 480 }, frameRate: { ideal: 24, max: 30 }, facingMode: "user" };
    let ICE_SERVERS = [
      { urls: "stun:stun.l.google.com:19302" },
      { urls: "stun:stun1.l.google.com:19302" }
    ];

    async function loadIceServers() {
      try {
        const r = await fetch("/api/ice");
        if (r.ok) {
          const d = await r.json();
          if (Array.isArray(d.iceServers) && d.iceServers.length) ICE_SERVERS = d.iceServers;
        }
      } catch (_) {}
    }
    loadIceServers();

    function createPeerConnection(targetUser) {
      const pc = new RTCPeerConnection({
        iceServers: ICE_SERVERS,
        iceTransportPolicy: "all",    // try STUN first, TURN as fallback
        bundlePolicy: "max-bundle",
        rtcpMuxPolicy: "require"
      });
      // NOTE: do not clear pendingIceCandidates here; the callee queues the
      // caller's candidates while ringing and must keep them until accept.
      pc.onicecandidate = e => {
        if (e.candidate) {
          sendFrame({ type: "call_signal", target: targetUser, signal: { candidate: e.candidate } });
        }
      };
      pc.ontrack = e => {
        const stream = e.streams[0] || new MediaStream([e.track]);
        // Video calls play audio+video through the <video> element; voice calls
        // use the hidden <audio> element. Never both, to avoid double audio.
        const el = document.getElementById(callIsVideo ? "remoteVideo" : "remoteAudio");
        if (el.srcObject !== stream) el.srcObject = stream;
        el.play().catch(() => {});
      };
      pc.onconnectionstatechange = () => {
        if (pc.connectionState === "connected") {
          startCallTimer(targetUser);
        } else if (pc.connectionState === "failed" || pc.connectionState === "disconnected") {
          document.getElementById("callStatus").textContent = "Connection " + pc.connectionState;
        }
      };
      return pc;
    }

    async function flushIceCandidates() {
      if (!peerConnection || !peerConnection.remoteDescription) return;
      for (const c of pendingIceCandidates) {
        try { await peerConnection.addIceCandidate(new RTCIceCandidate(c)); } catch (_) {}
      }
      pendingIceCandidates = [];
    }

    function startCallTimer(name) {
      clearInterval(callTimerInterval);
      callSeconds = 0;
      document.getElementById("callStatus").textContent = "Connected  00:00";
      callTimerInterval = setInterval(() => {
        callSeconds += 1;
        const m = String(Math.floor(callSeconds / 60)).padStart(2, "0");
        const s = String(callSeconds % 60).padStart(2, "0");
        document.getElementById("callStatus").textContent = `Connected  ${m}:${s}`;
      }, 1000);
    }

    // Get mic (+ camera for video). If the camera is unavailable/denied on a
    // video call, fall back to audio-only so the call can still go ahead.
    async function getCallMedia(wantVideo) {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        throw new Error("media devices unavailable (HTTPS required)");
      }
      if (wantVideo) {
        try {
          return await navigator.mediaDevices.getUserMedia({ audio: true, video: VIDEO_CONSTRAINTS });
        } catch (err) {
          pushSystem("Camera unavailable (" + err.message + "); continuing with audio only.", true);
        }
      }
      return await navigator.mediaDevices.getUserMedia({ audio: true });
    }

    function attachLocalPreview() {
      const lv = document.getElementById("localVideo");
      if (callIsVideo && localCallStream && localCallStream.getVideoTracks().length) {
        lv.srcObject = localCallStream;
        lv.style.display = "";
        lv.play().catch(() => {});
      } else {
        lv.srcObject = null;
        lv.style.display = "none";
      }
    }

    async function startCall(targetUser, withVideo = false) {
      if (!sessionId) return;
      if (peerConnection) { pushSystem("You are already in a call.", true); return; }
      await loadIceServers();   // always fetch fresh TURN credentials before calling
      callIsVideo = !!withVideo;
      try {
        localCallStream = await getCallMedia(callIsVideo);
      } catch (err) {
        pushSystem("Microphone access denied: " + err.message, true);
        callIsVideo = false;
        return;
      }
      activeCallTarget = targetUser;
      isMuted = false;
      isCameraOff = false;
      pendingIceCandidates = [];
      peerConnection = createPeerConnection(targetUser);
      localCallStream.getTracks().forEach(t => peerConnection.addTrack(t, localCallStream));
      // Always ask to receive video on a video call, even if our camera failed.
      if (callIsVideo && !localCallStream.getVideoTracks().length) {
        peerConnection.addTransceiver("video", { direction: "recvonly" });
      }
      const offer = await peerConnection.createOffer();
      await peerConnection.setLocalDescription(offer);
      sendFrame({ type: "call_request", target: targetUser, call_type: callIsVideo ? "video" : "voice", signal: offer });
      showCallModal(targetUser, callIsVideo ? "Video calling..." : "Calling...", "outgoing");
    }

    async function acceptCall() {
      if (!pendingCallFrom || !pendingCallFrom.signal) {
        pushSystem("Call offer missing; cannot answer.", true);
        hideCallModal();
        return;
      }
      await loadIceServers();   // fetch fresh TURN creds before answering
      const { from, signal } = pendingCallFrom;
      callIsVideo = pendingCallFrom.callType === "video";
      try {
        localCallStream = await getCallMedia(callIsVideo);
      } catch (err) {
        pushSystem("Microphone access denied: " + err.message, true);
        rejectCall();
        return;
      }
      activeCallTarget = from;
      isMuted = false;
      isCameraOff = false;
      peerConnection = createPeerConnection(from);
      localCallStream.getTracks().forEach(t => peerConnection.addTrack(t, localCallStream));
      await peerConnection.setRemoteDescription(new RTCSessionDescription(signal));
      await flushIceCandidates();
      const answer = await peerConnection.createAnswer();
      await peerConnection.setLocalDescription(answer);
      sendFrame({ type: "call_answer", target: from, signal: answer });
      pendingCallFrom = null;
      showCallModal(from, callIsVideo ? "Connecting video..." : "Connecting audio...", "active");
    }

    function toggleCamera() {
      if (!localCallStream) return;
      const tracks = localCallStream.getVideoTracks();
      if (!tracks.length) return;
      isCameraOff = !isCameraOff;
      tracks.forEach(t => { t.enabled = !isCameraOff; });   // peer sees black frames
      const btn = document.getElementById("camBtn");
      btn.textContent = isCameraOff ? "Camera On" : "Camera Off";
      btn.classList.toggle("off", isCameraOff);
      document.getElementById("localVideo").style.visibility = isCameraOff ? "hidden" : "visible";
    }

    function toggleMute() {
      if (!localCallStream) return;
      isMuted = !isMuted;
      localCallStream.getAudioTracks().forEach(t => { t.enabled = !isMuted; });
      const btn = document.getElementById("muteBtn");
      btn.textContent = isMuted ? "Unmute" : "Mute";
      btn.classList.toggle("muted", isMuted);
    }

    function rejectCall() {
      if (pendingCallFrom) {
        sendFrame({ type: "call_reject", target: pendingCallFrom.from });
        pendingCallFrom = null;
      }
      pendingIceCandidates = [];
      if (!peerConnection) callIsVideo = false;
      hideCallModal();
    }

    function currentCallPeer() {
      return activeCallTarget || (pendingCallFrom && pendingCallFrom.from) || null;
    }

    function cleanupCallMedia() {
      clearInterval(callTimerInterval);
      if (peerConnection) { peerConnection.close(); peerConnection = null; }
      if (localCallStream) {
        localCallStream.getTracks().forEach(t => t.stop());
        localCallStream = null;
      }
      ["remoteAudio", "remoteVideo", "localVideo"].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.srcObject = null;
      });
      pendingIceCandidates = [];
      activeCallTarget = null;
      isMuted = false;
      isCameraOff = false;
      callIsVideo = false;
    }

    function endCall() {
      if (activeCallTarget) sendFrame({ type: "call_end", target: activeCallTarget });
      cleanupCallMedia();
      hideCallModal();
    }

    function showCallModal(name, status, mode) {
      document.getElementById("callName").textContent = name;
      document.getElementById("callStatus").textContent = status;
      const acceptBtn = document.getElementById("acceptBtn");
      const muteBtn = document.getElementById("muteBtn");
      const rejectBtn = document.getElementById("rejectBtn");

      const camBtn = document.getElementById("camBtn");
      const hasCam = !!(localCallStream && localCallStream.getVideoTracks().length);

      // Video layout only once we have media (outgoing/active), not while ringing.
      document.getElementById("callCard").classList.toggle("video", callIsVideo && mode !== "incoming");
      attachLocalPreview();

      acceptBtn.style.display = mode === "incoming" ? "" : "none";
      muteBtn.style.display = mode === "active" ? "" : "none";
      muteBtn.textContent = isMuted ? "Unmute" : "Mute";
      muteBtn.classList.toggle("muted", isMuted);
      camBtn.style.display = (callIsVideo && hasCam && mode !== "incoming") ? "" : "none";
      camBtn.textContent = isCameraOff ? "Camera On" : "Camera Off";
      camBtn.classList.toggle("off", isCameraOff);

      if (mode === "incoming") {
        rejectBtn.textContent = "Decline";
        rejectBtn.onclick = rejectCall;
      } else {
        rejectBtn.textContent = "End";
        rejectBtn.onclick = endCall;
      }
      document.getElementById("callModal").style.display = "flex";
    }

    function hideCallModal() {
      document.getElementById("callModal").style.display = "none";
    }

    function threadKeyForDm(targets, sender) {
      const participants = new Set(targets || []);
      if (sender) participants.add(sender);
      if (myUsername) participants.delete(myUsername);
      const sorted = Array.from(participants).sort();
      return "dm:" + sorted.join(",");
    }

    function pushThreadItem(key, item) {
      if (!threads[key]) threads[key] = [];
      threads[key].push(item);
      if (key !== activeThread) {
        unread[key] = (unread[key] || 0) + 1;
      }
      if (key === activeThread) {
        renderMessages();
      } else {
        renderSidebar();
      }
    }

    function pushSystem(text, isErr = false) {
      pushThreadItem(activeThread, { kind: "sys", text, isErr });
    }

    function toggleSidebar() {
      document.querySelector(".sidebar").classList.toggle("open");
    }

    function selectThread(key) {
      activeThread = key;
      unread[key] = 0;
      document.querySelector(".sidebar").classList.remove("open");
      renderHeader();
      renderSidebar();
      renderMessages();
    }

    function renderHeader() {
      const av = document.getElementById("headerAvatar");
      const title = document.getElementById("headerTitle");
      const sub = document.getElementById("headerSub");
      const actions = document.getElementById("headerActions");
      actions.innerHTML = "";

      if (activeThread.startsWith("group:")) {
        const gname = activeThread.slice(6);
        const members = groupsData[gname] || [];
        const joined = myUsername && members.includes(myUsername);
        av.className = "avatar group";
        av.textContent = "#";
        title.textContent = "#" + gname;
        sub.textContent = members.length ? `Members: ${members.join(", ")}` : "Group chat";

        if (sessionId) {
          if (!joined) {
            const b = document.createElement("button");
            b.className = "btn small";
            b.textContent = "Join Group";
            b.onclick = () => sendFrame({type: "group_join", group: gname});
            actions.appendChild(b);
          } else if (gname !== "general") {
            const b = document.createElement("button");
            b.className = "btn secondary small";
            b.textContent = "Leave";
            b.onclick = () => {
              sendFrame({type: "group_leave", group: gname});
              selectThread("group:general");
            };
            actions.appendChild(b);
          }
        }
      } else {
        const targets = activeThread.slice(3).split(",");
        av.className = "avatar dm";
        av.textContent = targets.length > 1 ? String(targets.length) : targets[0].slice(0, 2).toUpperCase();
        title.textContent = targets.join(", ");
        sub.textContent = targets.length > 1 ? "Multi-user Direct Message (1-to-" + targets.length + ")" : "Direct Message (1-to-1)";

        // Voice call button (1-to-1 DMs only)
        if (sessionId && targets.length === 1) {
          const callBtn = document.createElement("button");
          callBtn.className = "btn small";
          callBtn.style.background = "#00a884";
          callBtn.style.color = "#fff";
          callBtn.innerHTML = `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7A2 2 0 0 1 22 16.92z"></path></svg> Call`;
          callBtn.onclick = () => startCall(targets[0], false);
          actions.appendChild(callBtn);

          const videoBtn = document.createElement("button");
          videoBtn.className = "btn small";
          videoBtn.style.background = "#00a884";
          videoBtn.style.color = "#fff";
          videoBtn.innerHTML = `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="23 7 16 12 23 17 23 7"></polygon><rect x="1" y="5" width="15" height="14" rx="2" ry="2"></rect></svg> Video`;
          videoBtn.onclick = () => startCall(targets[0], true);
          actions.appendChild(videoBtn);
        }
      }
    }

    function renderMessages() {
      const log = document.getElementById("chatLog");
      log.innerHTML = "";
      const items = threads[activeThread] || [];
      const activeMe = myUsername || lastUsername;
      if (items.length === 0) {
        const empty = document.createElement("div");
        empty.className = "empty-state";
        if (!sessionId) {
          empty.innerHTML = "<strong>Welcome to TCP Chat</strong>Enter a username above and click <b>Connect</b> to join #general, message online users, or send voice notes.";
        } else {
          empty.innerHTML = "<strong>No messages yet</strong>Send a text message or use the microphone below to start chatting.";
        }
        log.appendChild(empty);
        return;
      }
      items.forEach(item => {
        if (item.kind === "sys") {
          const pill = document.createElement("div");
          pill.className = "sys-pill" + (item.isErr ? " err" : "");
          pill.textContent = item.text;
          log.appendChild(pill);
          return;
        }
        const isMe = Boolean(activeMe && item.sender === activeMe);
        const row = document.createElement("div");
        row.className = "bubble-row " + (isMe ? "me" : "them");

        const bubble = document.createElement("div");
        bubble.className = "bubble";

        if (!isMe) {
          const s = document.createElement("div");
          s.className = "sender-name";
          s.textContent = item.sender;
          bubble.appendChild(s);
        }

        if (item.kind === "voice") {
          // Voice note bubble with inline audio player
          const vw = document.createElement("div");
          vw.className = "voice-bubble";
          vw.innerHTML = `<span class="voice-icon" aria-hidden="true"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="2" width="6" height="12" rx="3"></rect><path d="M5 10a7 7 0 0 0 14 0"></path><line x1="12" y1="17" x2="12" y2="21"></line></svg></span>`;
          const aud = document.createElement("audio");
          aud.controls = true;
          aud.src = "data:" + item.mime + ";base64," + item.audio;
          vw.appendChild(aud);
          bubble.appendChild(vw);
        } else {
          const body = document.createElement("div");
          body.className = "msg-text";
          body.textContent = item.text;
          bubble.appendChild(body);
        }

        const foot = document.createElement("div");
        foot.className = "msg-footer";
        foot.textContent = item.ts || "";
        bubble.appendChild(foot);

        row.appendChild(bubble);
        log.appendChild(row);
      });
      log.scrollTop = log.scrollHeight;
    }

    function renderSidebar() {
      const gDiv = document.getElementById("groupsList");
      gDiv.innerHTML = "";
      const groupEntries = Object.entries(groupsData);
      if (groupEntries.length === 0) {
        const empty = document.createElement("div");
        empty.className = "list-empty";
        empty.textContent = sessionId ? "No groups available." : "Connect to view groups.";
        gDiv.appendChild(empty);
      }
      groupEntries.forEach(([gname, members]) => {
        const key = "group:" + gname;
        const item = document.createElement("div");
        item.className = "chat-item" + (activeThread === key ? " active" : "");
        const joined = myUsername && members.includes(myUsername);
        const count = unread[key] || 0;
        item.innerHTML = `
          <div class="avatar group">#</div>
          <div class="chat-meta">
            <div class="chat-name">#${gname}</div>
            <div class="chat-sub">${joined ? "Joined" : "Click to view"} - ${members.length} online</div>
          </div>
          ${count ? `<span class="badge">${count}</span>` : ""}
        `;
        item.onclick = () => selectThread(key);
        gDiv.appendChild(item);
      });

      const uDiv = document.getElementById("usersList");
      uDiv.innerHTML = "";
      const otherUsers = usersData.filter(u => u !== myUsername);
      if (otherUsers.length === 0) {
        const empty = document.createElement("div");
        empty.className = "list-empty";
        empty.textContent = sessionId ? "No other users online yet." : "Connect to see online users.";
        uDiv.appendChild(empty);
      }
      otherUsers.forEach(u => {
        const key = "dm:" + u;
        const count = unread[key] || 0;
        const item = document.createElement("div");
        item.className = "chat-item" + (activeThread === key ? " active" : "");

        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.checked = selectedUsers.has(u);
        cb.onclick = (e) => e.stopPropagation();
        cb.onchange = () => {
          if (cb.checked) selectedUsers.add(u);
          else selectedUsers.delete(u);
        };

        const av = document.createElement("div");
        av.className = "avatar dm";
        av.textContent = u.slice(0, 2).toUpperCase();

        const meta = document.createElement("div");
        meta.className = "chat-meta";
        meta.innerHTML = `<div class="chat-name">${u}</div><div class="chat-sub">Click for 1-to-1 chat</div>`;

        item.appendChild(cb);
        item.appendChild(av);
        item.appendChild(meta);
        if (count) {
          const b = document.createElement("span");
          b.className = "badge";
          b.textContent = String(count);
          item.appendChild(b);
        }
        item.onclick = () => selectThread(key);
        uDiv.appendChild(item);
      });

      const totalUnread = Object.values(unread).reduce((acc, n) => acc + (n || 0), 0);
      const mb = document.getElementById("menuBadge");
      if (mb) {
        mb.textContent = totalUnread > 99 ? "99+" : String(totalUnread);
        mb.classList.toggle("show", totalUnread > 0);
      }
    }

    function toggleAdvConn() {
      document.getElementById("connAdv").classList.toggle("open");
    }

    function setConnectedUi(connected, infoText) {
      const btn = document.getElementById("connBtn");
      const st = document.getElementById("status");
      const msgInput = document.getElementById("msgInput");
      const sendBtn = document.getElementById("sendBtn");
      const micBtn = document.getElementById("micBtn");
      const newGroup = document.getElementById("newGroup");
      const newGroupBtn = document.getElementById("newGroupBtn");
      const multiDmBtn = document.getElementById("multiDmBtn");
      document.body.classList.toggle("is-connected", connected);
      ["host", "port", "username"].forEach(id => document.getElementById(id).disabled = connected);
      msgInput.disabled = !connected;
      sendBtn.disabled = !connected;
      micBtn.disabled = !connected;
      newGroup.disabled = !connected;
      newGroupBtn.disabled = !connected;
      multiDmBtn.disabled = !connected;
      msgInput.placeholder = connected ? "Type a message..." : "Connect to start chatting...";
      if (connected) {
        document.getElementById("connAdv").classList.remove("open");
        btn.textContent = "Disconnect";
        btn.className = "btn danger";
        st.textContent = infoText;
        st.title = infoText;
        st.className = "status ok";
      } else {
        btn.textContent = "Connect";
        btn.className = "btn";
        st.textContent = "Disconnected";
        st.title = "";
        st.className = "status";
        groupsData = {};
        usersData = [];
        renderSidebar();
        renderHeader();
      }
      renderMessages();
    }

    async function toggleConnect() {
      if (sessionId) {
        try {
          await fetch("/api/disconnect", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({session_id: sessionId})
          });
        } catch (_) {}
        cleanupSession();
        return;
      }

      const host = document.getElementById("host").value.trim();
      const port = parseInt(document.getElementById("port").value.trim(), 10);
      const username = document.getElementById("username").value.trim();
      if (!host || !port || !username) {
        pushSystem("Host, Port, and Username are required.", true);
        if (!username) document.getElementById("username").focus();
        return;
      }

      try {
        const res = await fetch("/api/connect", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({host, port, username})
        });
        const data = await res.json();
        if (!res.ok) {
          pushSystem(data.error || "Connection failed", true);
          return;
        }

        sessionId = data.session_id;
        pollFailures = 0;
        setConnectedUi(true, `${username} · Connected (${data.local} -> ${data.remote})`);
        schedulePoll(100);
      } catch (err) {
        pushSystem("Could not reach Web UI server: " + err.message, true);
      }
    }

    function schedulePoll(delayMs = 200) {
      if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; }
      if (!sessionId) return;
      pollTimer = setTimeout(pollEvents, delayMs);
    }

    function cleanupSession() {
      sessionId = null;
      myUsername = null;
      selectedUsers.clear();
      pollFailures = 0;
      if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; }
      setConnectedUi(false, "");
    }

    async function pollEvents() {
      if (!sessionId) return;
      const currentSid = sessionId;
      try {
        const res = await fetch(`/api/poll?session_id=${encodeURIComponent(currentSid)}`);
        if (currentSid !== sessionId) return;
        if (!res.ok) {
          if (res.status === 404) {
            pushSystem("Session ended on server.", true);
            cleanupSession();
            return;
          }
          throw new Error("HTTP " + res.status);
        }
        pollFailures = 0;
        const data = await res.json();
        for (const ev of data.events) {
          if (ev.kind === "disconnected") {
            pushSystem(ev.payload);
            cleanupSession();
            return;
          } else if (ev.kind === "error") {
            pushSystem("Protocol error: " + ev.payload, true);
          } else if (ev.kind === "message") {
            handleMsg(ev.payload);
          }
        }
        schedulePoll(200);
      } catch (e) {
        if (currentSid !== sessionId) return;
        pollFailures += 1;
        if (pollFailures >= 5) {
          pushSystem("Lost connection to Web UI server.", true);
          cleanupSession();
        } else {
          schedulePoll(500);
        }
      }
    }

    function handleMsg(msg) {
      if (msg.type === "welcome") {
        myUsername = msg.username;
        lastUsername = msg.username;
        groupsData = msg.groups || {};
        usersData = msg.users || [];
        pushSystem(msg.message);
        renderSidebar();
        renderHeader();
        renderMessages();
      } else if (msg.type === "state") {
        groupsData = msg.groups || {};
        usersData = msg.users || [];
        renderSidebar();
        renderHeader();
      } else if (msg.type === "group_msg") {
        pushThreadItem("group:" + msg.group, {
          kind: "msg",
          sender: msg.sender,
          text: msg.text,
          ts: msg.ts
        });
      } else if (msg.type === "dm") {
        const key = threadKeyForDm(msg.targets, msg.sender);
        pushThreadItem(key, {
          kind: "msg",
          sender: msg.sender,
          text: msg.text,
          ts: msg.ts
        });
      } else if (msg.type === "voice_note") {
        const key = msg.targets
          ? threadKeyForDm(msg.targets, msg.sender)
          : "group:" + msg.group;
        pushThreadItem(key, {
          kind: "voice",
          sender: msg.sender,
          audio: msg.audio,
          mime: msg.mime || "audio/webm",
          ts: msg.ts
        });
      } else if (msg.type === "call_request") {
        if (peerConnection || pendingCallFrom) {
          // Already busy: decline the second caller instead of clobbering state.
          sendFrame({ type: "call_reject", target: msg.caller });
          return;
        }
        const isVideo = msg.call_type === "video";
        pendingCallFrom = { from: msg.caller, signal: msg.signal, callType: isVideo ? "video" : "voice" };
        callIsVideo = isVideo;
        showCallModal(msg.caller, isVideo ? "Incoming video call..." : "Incoming voice call...", "incoming");
      } else if (msg.type === "call_answer") {
        if (peerConnection && msg.signal) {
          peerConnection.setRemoteDescription(new RTCSessionDescription(msg.signal))
            .then(() => flushIceCandidates());
          showCallModal(activeCallTarget || msg.from, callIsVideo ? "Connecting video..." : "Connecting audio...", "active");
        }
      } else if (["call_signal", "call_reject", "call_end", "call_answer"].includes(msg.type)
                 && msg.from && msg.from !== currentCallPeer()) {
        // Signal from someone who is not our current peer (e.g. a caller we
        // auto-declined as busy): ignore so it can't disturb the active call.
        return;
      } else if (msg.type === "call_signal") {
        if (msg.signal && msg.signal.candidate) {
          if (peerConnection && peerConnection.remoteDescription) {
            peerConnection.addIceCandidate(new RTCIceCandidate(msg.signal.candidate)).catch(() => {});
          } else {
            pendingIceCandidates.push(msg.signal.candidate);
          }
        }
      } else if (msg.type === "call_reject") {
        pushSystem((msg.from || "User") + " declined the call.");
        cleanupCallMedia();
        hideCallModal();
      } else if (msg.type === "call_end") {
        pushSystem("Call with " + (msg.from || "user") + " ended.");
        pendingCallFrom = null;   // caller may hang up while we're still ringing
        cleanupCallMedia();
        hideCallModal();
      } else if (msg.type === "system") {
        pushSystem(msg.text);
      } else if (msg.type === "error") {
        pushSystem(`[${msg.code}] ${msg.message}`, true);
        if (msg.code === "INVALID_USERNAME" || msg.code === "USERNAME_TAKEN") {
          cleanupSession();
        }
      }
    }

    async function sendFrame(payload) {
      if (!sessionId) {
        pushSystem("Connect to a server first.", true);
        return;
      }
      await fetch("/api/send", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({session_id: sessionId, payload})
      });
    }

    function createGroup() {
      const input = document.getElementById("newGroup");
      const group = input.value.trim().toLowerCase();
      if (!group) return;
      sendFrame({type: "group_create", group});
      input.value = "";
      selectThread("group:" + group);
    }

    function startMultiDm() {
      const chosen = Array.from(selectedUsers).sort();
      if (chosen.length === 0) {
        pushSystem("Check 1 or more users to start a direct chat.", true);
        return;
      }
      selectThread("dm:" + chosen.join(","));
    }

    function sendMsg() {
      const input = document.getElementById("msgInput");
      const text = input.value.trim();
      if (!text) return;
      if (activeThread.startsWith("dm:")) {
        const targets = activeThread.slice(3).split(",");
        sendFrame({type: "dm", targets, text});
      } else {
        const group = activeThread.slice(6);
        sendFrame({type: "group_msg", group, text});
      }
      input.value = "";
      input.focus();
    }

    // Keep layout sized cleanly above mobile virtual keyboards (iOS Safari & Android Chrome)
    function syncViewportHeight() {
      const vv = window.visualViewport;
      const h = vv ? vv.height : window.innerHeight;
      document.documentElement.style.setProperty("--app-height", h + "px");
      if (vv && vv.offsetTop > 0) {
        window.scrollTo(0, 0);
      }
      const log = document.getElementById("chatLog");
      if (log) {
        requestAnimationFrame(() => { log.scrollTop = log.scrollHeight; });
      }
    }

    if (window.visualViewport) {
      window.visualViewport.addEventListener("resize", syncViewportHeight);
      window.visualViewport.addEventListener("scroll", syncViewportHeight);
    }
    window.addEventListener("resize", syncViewportHeight);
    document.getElementById("msgInput").addEventListener("focus", () => {
      setTimeout(syncViewportHeight, 120);
    });
    syncViewportHeight();

    renderSidebar();
    renderHeader();
    renderMessages();
  </script>
</body>
</html>
"""


@dataclass
class WebTcpSession:
    """Holds one browser tab's raw TCP socket and incoming event queue."""

    sock: socket.socket
    events: queue.Queue[dict[str, Any]] = field(default_factory=queue.Queue)
    running: threading.Event = field(default_factory=threading.Event)
    send_lock: threading.Lock = field(default_factory=threading.Lock)

    def send(self, payload: dict[str, Any]) -> None:
        data = encode_message(payload)
        with self.send_lock:
            self.sock.sendall(data)

    def close(self) -> None:
        self.running.clear()
        try:
            self.sock.close()
        except OSError:
            pass


SESSIONS: dict[str, WebTcpSession] = {}
SESSIONS_LOCK = threading.Lock()


def _tcp_reader(session_id: str, sess: WebTcpSession) -> None:
    buffer = FrameBuffer()
    while sess.running.is_set():
        try:
            chunk = sess.sock.recv(4096)
        except OSError as exc:
            if sess.running.is_set():
                sess.events.put({"kind": "disconnected", "payload": f"Socket error: {exc}"})
            break
        if not chunk:
            if sess.running.is_set():
                sess.events.put({"kind": "disconnected", "payload": "Server closed the connection."})
            break
        for msg, err in buffer.feed(chunk):
            if err:
                sess.events.put({"kind": "error", "payload": err})
            elif msg:
                sess.events.put({"kind": "message", "payload": msg})
    sess.close()


class ChatWebHandler(BaseHTTPRequestHandler):
    """HTTP handler for the local browser chat UI and TCP bridge API."""

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(self, code: int, data: dict[str, Any]) -> None:
        body = json.dumps(data).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/":
            body = HTML_PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed.path == "/api/ice":
            ice: list[dict[str, Any]] = [
                {"urls": "stun:stun.l.google.com:19302"},
                {"urls": "stun:stun1.l.google.com:19302"},
            ]
            turn_url = os.getenv("TURN_URL", "").strip()
            turn_user = os.getenv("TURN_USER", "").strip()
            turn_pass = os.getenv("TURN_PASS", "").strip()
            if turn_url and turn_user and turn_pass:
                import re as _re
                m = _re.match(r"turns?:([^:?]+):?(\d+)?", turn_url)
                if m:
                    turn_host = m.group(1)
                    turn_port = m.group(2) or "5001"
                    creds: dict[str, Any] = {"username": turn_user, "credential": turn_pass}
                    # UDP relay (primary)
                    ice.append({"urls": f"turn:{turn_host}:{turn_port}?transport=udp", **creds})
                    # TCP relay (fallback for firewalled networks / mobile)
                    ice.append({"urls": f"turn:{turn_host}:{turn_port}?transport=tcp", **creds})
                else:
                    ice.append({"urls": turn_url, "username": turn_user, "credential": turn_pass})
            self._send_json(200, {"iceServers": ice})
            return

        if parsed.path == "/api/poll":
            qs = parse_qs(parsed.query)
            sid = (qs.get("session_id") or [""])[0]
            with SESSIONS_LOCK:
                sess = SESSIONS.get(sid)
            if sess is None:
                self._send_json(404, {"error": "Unknown session"})
                return
            events: list[dict[str, Any]] = []
            while not sess.events.empty():
                events.append(sess.events.get_nowait())
            self._send_json(200, {"events": events})
            return

        self._send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:
        try:
            body = self._read_json()
        except Exception:
            self._send_json(400, {"error": "Invalid JSON body"})
            return

        if self.path == "/api/connect":
            host = str(body.get("host", "127.0.0.1")).strip()
            port = int(body.get("port", 5000))
            username = str(body.get("username", "")).strip()
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(5.0)
                sock.connect((host, port))
                sock.settimeout(None)
            except OSError as exc:
                self._send_json(502, {"error": f"TCP connect failed: {exc}"})
                return

            sid = uuid.uuid4().hex
            sess = WebTcpSession(sock=sock)
            sess.running.set()
            with SESSIONS_LOCK:
                SESSIONS[sid] = sess

            threading.Thread(target=_tcp_reader, args=(sid, sess), daemon=True).start()
            sess.send({"type": "register", "username": username})
            local_ip, local_port = sock.getsockname()
            self._send_json(200, {"session_id": sid, "local": f"{local_ip}:{local_port}", "remote": f"{host}:{port}"})
            return

        sid = str(body.get("session_id", ""))
        with SESSIONS_LOCK:
            sess = SESSIONS.get(sid)
        if sess is None:
            self._send_json(404, {"error": "Unknown session"})
            return

        if self.path == "/api/disconnect":
            try:
                sess.send({"type": "quit"})
            except OSError:
                pass
            sess.close()
            with SESSIONS_LOCK:
                SESSIONS.pop(sid, None)
            self._send_json(200, {"ok": True})
            return

        if self.path == "/api/send":
            payload = body.get("payload")
            if not isinstance(payload, dict):
                self._send_json(400, {"error": "Missing payload"})
                return
            try:
                sess.send(payload)
            except OSError as exc:
                self._send_json(502, {"error": str(exc)})
                return
            self._send_json(200, {"ok": True})
            return

        self._send_json(404, {"error": "Not found"})


def main() -> None:
    parser = argparse.ArgumentParser(description="Browser Web UI for TCP Chat")
    parser.add_argument("--web-host", default="127.0.0.1", help="Web UI bind host (default: 127.0.0.1)")
    parser.add_argument("--web-port", type=int, default=int(os.getenv("WEB_PORT", "8080")), help="Web UI port (default: 8080)")
    args = parser.parse_args()

    httpd = ThreadingHTTPServer((args.web_host, args.web_port), ChatWebHandler)
    print(f"TCP Chat Web UI running at http://{args.web_host}:{args.web_port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("Shutting down Web UI...")
    finally:
        with SESSIONS_LOCK:
            for sess in list(SESSIONS.values()):
                sess.close()
            SESSIONS.clear()
        httpd.server_close()


if __name__ == "__main__":
    main()
