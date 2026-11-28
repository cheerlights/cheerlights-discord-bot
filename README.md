# CheerLights Discord Bot
This bot was created for use in the CheerLights Discord Server.

It will allow you to get the current color and set a new color.

---

## Bot Commands

The bot uses a keyboard button interface to make life easier. 

To invoke the bot use ```/cheerlights``` and then follow the onscreen button prompts:

* **Get Color** shows the current CheerLights color.
* **Set Color** shows a palette of the 11 CheerLights colors (red, green, blue, cyan, white, oldlace, purple, magenta, yellow, orange, pink). Click one to send it to CheerLights.

All replies are private (only the person who clicked sees them). A user can only send a color every ```msg_wait_time``` seconds, and users on the block list cannot send colors at all (see below).

## Installation/Setup

#### Installation Steps
1) Obtain API Keys
2) Clone Repo 
3) Set Connection Configuration
4) Install Dependencies
   a) install library dependencies (if not running in Docker)
   b) Build container (if using Docker)
5) Create the logging database (if logging is enabled)
6) Start Script
   a) Use run scripts below (if not running in Docker)
   b) Start Container (if running in Docker)

Remember that all the commands shared here are for Linux. So if you want you can run this on a Linux Server or even a Raspberry Pi.

If you want to run this on a Windows or Mac machine, you will need to install Python3 and be familiar installing from a requirements.txt.

The bot is built and tested with Python 3.13 (the Docker image uses ```python:3.13-slim```). All dependencies in ```requirements.txt``` are pinned to exact versions.

#### Obtaining API Keys

The first step in this process will be obtaining the API keys that you need. 

###### Discord

* Go to: [https://discord.com/developers/applications](https://discord.com/developers/applications)
* Click ```New Application```
* Give it a name (I called it CheerLights)
* On the next screen, you can upload an avatar for the bot.
* Click the ```bot``` selection under settings
* Click ```Add Bot```
* Give it a Name (I used the same name )
* Then Copy the Bot Token (you will need this for the ```config.json``` part of the script)
* Turn off ```Public Bot```
* Make sure to turn on the ```Message Intents``` Setting under ```Privileged Gateway Intents```.
* Save Settings
* Click ```OAuth2``` and then ```URL Generator```
* For Scope Choose ```bot``` and ```appplications.commands```
* For Permissions, choose the following:
    - Under General Permissions:
        - Read Messages/View Channels
    - Under Text Permissions:
        - Send messages
        - Send Messages in threads
        - Embed Links
        - Attach Files
        - Read message History
        - Use Slash Commands
* Copy the generated URL
* Paste it into a browser window Address bar
* Choose the Server you want to authorize it to and then click authorize.
* It should pop into the server.
* Next you will need to get your server id.
  * To get this, you will need to, on Discord, go into ```User Settings```->```Advanced``` and turn on ```Developer Mode``` (if it is not already on.)
  * Then just right click on your server's icon and click ```Copy ID```. Then go back into your ```config.json``` and paste that ID in the ```server_id``` field.

Once you have the keys you need, you will eventually copy them into the appropriate places in the ```config.json``` file, but now we need to get the files and get things installed.


#### Installing the Script

The next step is installing the needed packages, cloning the repo to get the script and then installing the needed libraries for the script to work properly. 

There are two methods to run this script, Manually (bare metal essentially) or in Docker (Recommended)

##### Manual Installation

If you choose to not run this in Docker, you will need to take some steps to get this script installed. First we need to install some additional programs and the libraries that the script needs.

Please run the following commands:

```bash
sudo apt-get update && sudo apt-get -y upgrade && sudo apt-get -y dist-upgrade

sudo apt-get install python3 python3-pip git screen

git clone https://github.com/cheerlights/cheerlights-discord-bot.git

cd cheerlights-discord-bot

pip3 install -r requirements.txt
```

Now you have everything installed and are ready to configure the script.

##### Docker Configuration (Recommended)

To run using Docker, it is assumed you already have Docker and Docker compose installed on a host and working. There are plenty of installation instructions online to get Docker working.

Please run the following commands:

```bash
git clone https://github.com/cheerlights/cheerlights-discord-bot.git

cd cheerlights-discord-bot
```

The ```docker-compose.yaml``` file builds the image from the ```Dockerfile``` and mounts these files from the repository folder into the container, so they must exist before you start it:

* ```./data/config.json``` (the configuration, see below)
* ```./data/block_list.json``` (the block list, see below)
* ```./state``` (a folder where the bot saves its rate limiter; the container runs as user ID 1000, so this folder must be writable by that user)

The ```image:``` line in ```docker-compose.yaml``` names the maintainer's container registry. Change it to your own image name, or remove it, if you build the image yourself.

### Configure the Script
Copy ```config.example.json``` to ```data/config.json``` (create the ```data``` folder if it does not exist), and then edit it and configure the following:

```json
{
    "logging_enabled" : true,
    "msg_wait_time": 30,
    "button_timeout": 15,
    "discord": {
        "bot_token": "DISCORD BOT TOKEN",
        "server_id": "DISCORD SERVER ID"
        },

    "cl_wh": "CL WEBHOOK HERE",
    "wh_user": "WEBHOOK USER NAME",
    "wh_password": "WEBHOOK PASSWORD",

    "database": {
    "rdbms_type": "mssql",
    "credentials": {
      "username": "SQL USER NAME",
      "password": "SQL PASSWORD",
      "host": "HOST ADDRESS",
      "db": "LOGGING DB NAME"
    }
  }
}
```

- ```logging_enabled```: This is ```true``` or ```false```. If True it is enabled and will log all messages sent through the bot. This does require a database system for this to work. Supported Databases are below. If it is ```false```, the bot does not connect to a database at all and the ```database``` section is not needed.
- ```msg_wait_time```: This is the amount of time (in seconds) to delay letting a user send a message. This is to help with spamming.
- ```button_timeout```: Thi is the amount of time (in seconds) to wait before locking out the buttons on the screen. This is to help with spamming.
- ```discord```: This section is Discord Bot Settings.
    - ```bot_token```: This is the bot token gotten Earlier.
    - ```server_id```: This is the server id gotten earlier.
- ```cl_wh```: This is the CheerLights Processor Webhook.
- ```wh_user```: Webhook User Name
- ```wh_password```: Webhook Password
- ```database```: This is the database connection configuration for logging.
    - ```rdbms_type```: this is the database system type. Supported types are:
        - mysql - MySQL/MariaDB
        - postgresql - PostgreSQL
        - mssql - MS SQL Server
        - sqlite - SQLite (built in Database with Python)
    - ```credentials```: These are the credentials to connect to the database. For SQLite only ```db``` is used (it is the path of the database file, relative to the bot folder); the rest is ignored.
        - ```username```: SQL Username
        - ```password```: SQL Password
        - ```host```: ip address or FQDN of the host of the database server
        - ```db```: database name to use for logging. 
        - Note that if the Telegram bot is being used, you should use the same database and credentials here.
        - Also note that you should not use a system administrator user/password. You should create a user/password that has the ability to create databases and tables and insert data into tables.

The configuration is checked every time the bot starts. If something is missing or wrong, the bot stops and lists every problem it found. The configuration is only read at startup, so restart the bot (or container) after changing it.

The bot looks for ```config.json``` and ```block_list.json``` next to ```cheerlights_bot.py``` first and then in the ```data``` folder.

###### Passing secrets as environment variables

Instead of writing secrets in ```config.json```, you can set these environment variables. A variable that is set (and not empty) overrides the value in the file:

| Environment variable | Config value |
|---|---|
| ```DISCORD_BOT_TOKEN``` | ```discord.bot_token``` |
| ```CHEERLIGHTS_WEBHOOK_USER``` | ```wh_user``` |
| ```CHEERLIGHTS_WEBHOOK_PASSWORD``` | ```wh_password``` |
| ```DB_PASSWORD``` | ```database.credentials.password``` |

Copy ```block_list.example.json``` to ```data/block_list.json``` and remove the example row (or replace it with real users, see below). Leave the rest of the json structure, otherwise the program will error. An empty block list looks like this:

```json
{ "block_list": [] }
```

You will also need a webhook to send the messages to.

Keep ```data/config.json``` private: it contains your bot token and passwords. It should never be committed to a repository.


### Running the Script
Once you have the config file edited, you will need to create the logging database and table (unless they already exist, for example because the Telegram bot already uses them). This is only needed when ```logging_enabled``` is ```true```, and the bot will not start without the table in that case.

Run the Following command from the bot folder:

```bash
python3 -m src.db_create
```

It creates the database and the ```cheerlights_logs``` table if they are missing, and is safe to run again.

Then this can be run in one of two ways:

#### From the console

First you can run it in a screen session and let it run in the background:

```bash
screen -R cheerlights-discord-bot
```

Then in the new window:
```bash
cd cheerlights-discord-bot

python3 cheerlights_bot.py
```

It should say < Bot Name > has connected to Discord. Once that is done, hit ```CTRL-A-D``` to disconnect from the screen session. If something ever happens, you can reconnect to the session by typing:

```bash
screen -R cheerlights-discord-bot
```

#### Running in Docker (Recommended)

You can also run the bot in Docker. Make sure to have Docker installed and Docker-Compose installed.

Next run ```docker compose build```

Once the build is complete, you can then run ```docker compose up -d```. This should start the bot and have it connect. Use ```docker logs cheerlights_discordbot``` to see what it is doing.

### Block List

The ```block_list.json``` file allows the bot administrator to block users from using the bot. When edits are made to this file, they are automatically picked up by the script, so there is no need to restart the script or the container.

You will need to obtain the numeric userid of the user from Discord and copy it out. Put it in the file as text (in quotes), like this:

```json
{
    "block_list": [
        { "userid": "123456789012345678", "username": "example#0000" }
    ]
}
```

The ```userid``` field is what is checked. The ```username``` is where you put the username. This is more for reference in case you need to know who all is on the block list and who can be removed, etc. 

When a user is blocked, they will get a message in Discord that tells them they are blocked and will need to contact the bot administrator as to why and if they can be removed. They will not be able to use the interface when blocked.

### Rate Limiting

Each user can send a color once every ```msg_wait_time``` seconds. If the color cannot be sent (for example the webhook is down), the user is told so and is not made to wait. The bot saves who is waiting to ```state/rate_limits.json```, so restarting the bot does not reset the limits. This file is safe to delete.

### Logging

With ```logging_enabled``` set to ```true```, every action (get color, set color, blocked attempt, and failed sends) is added to the ```cheerlights_logs``` table. Messages from the bot's own operation (errors, warnings) go to the console, so with Docker they are in ```docker logs```.

### Tests

An offline test script is included. It runs a copy of the bot against a temporary SQLite database and a local stub web server, and never contacts Discord, CheerLights or your real database or configuration:

```bash
python3 tests/test_bot_simulation.py
```

---

## Change Log

- 11/27/2026 - Release 8.0
  - Configuration is checked at startup and every problem is listed; secrets can be passed as environment variables
  - Timeouts on the webhook and ThingSpeak calls; failures are reported to the user and a failed send does not count against the rate limit
  - Waiting on the network or database no longer freezes the bot for other users
  - Rate limiter is thread safe and is saved to ```state/rate_limits.json``` so it survives restarts
  - Database is only used when ```logging_enabled``` is ```true```; ```python3 -m src.db_create``` replaces ```db_setup.py```
  - Block list and configuration may be in the ```data``` folder; ```config.example.json``` and ```block_list.example.json``` added
  - The color buttons are generated from one list of colors
  - Dockerfile uses ```python:3.13-slim``` and runs as a non-root user; all dependencies are pinned; ```.dockerignore``` added
  - Added an offline test script (```tests/test_bot_simulation.py```)
  - Updates to README.md

- 11/25/2024 - Release 7.0
  - Changed how logging works.

- 05/02/2023 - Release 6.0
  - Addition of block list
  - Addition of logging
  - Removal of Twitter usage
  - Changed config.py to config.json
  - Moved from text commands to onscreen button interface
  - Updates to README.md

- 06/10/2022 - Release 3.0
  - Moved the commands interface to the new slash commands interface.
  - Updates to README.md file

- 01/30/2022 - Release 1.1
  - Refined how the color picker works in the code
  - Refined building the list of valid colors

- 12/21/2021 - Initial Release 1.0
