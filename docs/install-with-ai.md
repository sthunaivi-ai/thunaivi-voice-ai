# Install thunaivi with an AI coding assistant

Copy the prompt below into any AI coding assistant that can run commands on your computer:
**Claude Code, Google Antigravity, Cursor, Windsurf, GitHub Copilot (agent mode), OpenAI Codex**
or similar. It installs thunaivi on your own computer so you can try a test call in the browser.

What you need:
- Windows 10/11, Linux, or macOS
- 16 GB RAM recommended, and about 20 GB of free disk space
- An internet connection for the first install (it downloads the AI models)

This is for **trying thunaivi on your own computer**. For a real business phone line, use a
server (see the [README](../README.md#what-you-need)).

---

## Prompt for AI assistants that can run commands

````text
Install thunaivi on this computer for local testing, and then help me make a test call in the browser.

thunaivi is an open-source Tamil AI phone receptionist:
https://github.com/sthunaivi-ai/thunaivi-voice-ai
Read its README.md first. It is the source of truth. If anything below disagrees with the README, follow the README and tell me.

Work step by step. Before each step, tell me in one short sentence what you are about to do.

STEP 1: Check this computer
- Find the operating system, the CPU cores, the RAM and the free disk space. Tell me.
- If RAM is under 12 GB or free disk space is under 20 GB, warn me and ask if I still want to go on.

STEP 2: Get Docker ready. All thunaivi services use Docker "network_mode: host", so:
- Linux: use Docker Engine with the compose plugin.
- Windows: use WSL2 with Ubuntu, and Docker Engine installed INSIDE Ubuntu. Do not use Docker Desktop, because host networking does not work there the way thunaivi needs. Run every later command inside the Ubuntu (WSL) shell, and keep the project inside the Ubuntu home folder (for example ~/thunaivi-voice-ai), not under /mnt/c.
- macOS: Docker Desktop 4.34 or newer, with Settings > Resources > Network > "Enable host networking" turned on. Tell me that macOS is less tested.
- If something is missing, tell me exactly what you will install and ask me before installing it or using sudo.
- Check with: docker version, and docker compose version.

STEP 3: Get the code
- git clone https://github.com/sthunaivi-ai/thunaivi-voice-ai.git
- cd thunaivi-voice-ai

STEP 4: First-time setup
- Run: bash setup.sh
- It creates .env and softphone logins with random passwords. Show me the softphone logins it prints, and tell me to save them.
- Do NOT run install.sh. It is meant for a fresh internet server, and it changes the firewall.

STEP 5: Start everything (the first start downloads a lot, and can take 15 to 30 minutes)
- docker compose up -d --build
- docker compose exec ollama ollama pull qwen3:4b-instruct
- Watch docker compose logs app until it says "Ready for calls". Don't follow the logs forever: check them every so often, and give me short progress updates.

STEP 6: Create my admin login for the dashboard
- Ask me for my email address, then run:
  docker compose exec app python -m voiceagent.cli admin create <my email>
- It prints the password once. Show it to me and tell me to save it. Do not write it into any file.

STEP 7: Health check
- Run: bash check.sh
- Fix only what it reports, using its advice and the README "Troubleshooting" section.
- Warnings about the phone company (trunk), UDP ports or a domain name are expected on a local computer. Ignore those for local testing.

STEP 8: Test call in the browser
- Tell me to open http://localhost:8080 and log in with the admin login.
- Tell me to open the demo business, click "Test call" in the menu, press "Start call", allow the microphone, and speak in Tamil (for example "உங்க கடை எத்தனை மணி வரைக்கும் திறந்திருக்கும்?"). Headphones help.
- Replies take a few seconds on a computer without a GPU. That is normal.

RULES (always follow these)
- Never open ports to the internet, and never change the firewall. thunaivi listens on 127.0.0.1 only. Keep it that way.
- Never commit, upload or share .env, asterisk/pjsip_local.conf, asterisk/ari_local.conf or asterisk/pjsip_trunk.conf. They contain passwords.
- Don't edit thunaivi's source code to make the install work. If a step fails, show me the exact error, check the README, and suggest a fix.
- Ask me before deleting anything. Never run "docker compose down -v" unless I ask: it deletes all thunaivi data.
- Use free, local tools only. Don't sign me up for any paid service.

WHEN YOU ARE DONE, tell me:
- what you installed, and where
- how to stop thunaivi: docker compose down
- how to start it again: docker compose up -d
- how to check it: bash check.sh
- that a real business phone number needs a server and a SIP trunk from a phone company (README: "Connect your real phone number")
````

---

## Prompt for chat assistants that can't run commands

For ChatGPT, Gemini or Claude in the browser. It guides you, and you type the commands
yourself.

````text
I want to install thunaivi on my computer for local testing. It is an open-source Tamil AI phone receptionist:
https://github.com/sthunaivi-ai/thunaivi-voice-ai

Guide me one step at a time. Give me one command, wait for me to paste the output, then give the next one.

My computer: <Windows / Linux / Mac>, <RAM> GB RAM.

Important facts:
- All services use Docker "network_mode: host". On Windows, use WSL2 Ubuntu with Docker Engine installed inside Ubuntu (not Docker Desktop), and keep the project in the Ubuntu home folder. On Mac, use Docker Desktop 4.34+ with "Enable host networking" turned on.
- The steps are: git clone the repo, then bash setup.sh, docker compose up -d --build, docker compose exec ollama ollama pull qwen3:4b-instruct, and wait for "Ready for calls" in docker compose logs app. Then create an admin login with docker compose exec app python -m voiceagent.cli admin create <email>, run bash check.sh, open http://localhost:8080 and use "Test call".
- Do not use install.sh (it is for internet servers). Never open ports to the internet.
- Never ask me to paste passwords or the contents of .env into the chat.
````
