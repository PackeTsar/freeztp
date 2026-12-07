#!/usr/bin/env python3
"""
#####             FreeZTP Server             #####
#####        Written by John W Kerns         #####
#####       http://blog.packetsar.com        #####
#####  https://github.com/packetsar/freeztp  #####
"""

# Python native modules
import asyncio
import csv
import curses
import datetime
import io
import json
import logging
import os
import platform
# import re
import socket
import subprocess
import sys
import threading
import time

# External modules
absent_modules = []
try:
    import jinja2 as j2
    from jinja2 import meta
except ModuleNotFoundError as err:
    absent_modules.append(str(err).split()[-1].replace("'",""))
try:
    import pysnmp.hlapi.v3arch.asyncio as psa
except ModuleNotFoundError as err:
    absent_modules.append(str(err).split()[-1].replace("'",""))
try:
    import netaddr
except ModuleNotFoundError as err:
    absent_modules.append(str(err).split()[-1].replace("'",""))
try:
    import netifaces
except ModuleNotFoundError as err:
    absent_modules.append(str(err).split()[-1].replace("'",""))
try:
    import requests
except ModuleNotFoundError as err:
    absent_modules.append(str(err).split()[-1].replace("'",""))
try:
    import isc_dhcp_leases as isc
except ModuleNotFoundError as err:
    absent_modules.append(str(err).split()[-1].replace("'",""))
try:
    from requests_toolbelt import MultipartEncoder
except ModuleNotFoundError as err:
    absent_modules.append(str(err).split()[-1].replace("'",""))
try:
    import tftpy
except ModuleNotFoundError as err:
    absent_modules.append(str(err).split()[-1].replace("'",""))

# Private modules

VERSION = "v1.6.1a"

log = None
F_LEV = logging.INFO
C_LEV = logging.INFO
LOG_FILE = "/etc/ztp/ztp.log"

# Globals
osd = None
config = None
cache = None
cfact = None
integrations = None
external_keystores = None
external_templates = None
tracking = None
# Future use
# is_admin = os.geteuid() == 0

class os_detect:
    """Detect OS"""
    def __init__(self):
        self._dist = self._dist_detect()
        self._systemd = self._systemd_detect()
        self._pkgmgr = self._pkgmgr_detect()
        self._make_names()

    def _systemd_detect(self):
        params = {
            "capture_output": True,
            "text": True,
            "timeout": 10
        }
        try:
            _ = subprocess.run("systemctl", **params, check=True)
        except (subprocess.CalledProcessError, FileNotFoundError):
            return False
        return True

    def _pkgmgr_detect(self):
        checkpkgmgr = {}
        # checknames = ["yum", "apt", "apt-get"]
        checknames = ["apt"]
        params = {
            "capture_output": True,
            "text": True,
            "timeout": 10
        }
        for mgr in checknames:
            try:
                result = subprocess.run(mgr, **params, check=False)
            except FileNotFoundError:
                continue
            checkpkgmgr[len(result.stdout)] = mgr

        # PSC - Select item with longest output?? Obscure. Difficult to interpret.
        pkgmgr = checkpkgmgr[
            sorted(list(checkpkgmgr), key=int)[len(sorted(list(checkpkgmgr), key=int)) - 1]]
        return pkgmgr

    def _dist_detect(self):
        if platform.system() != "Linux":
            print("Unsupported OS Type!")
            sys.exit()
        return "debian"

    def _make_names(self):
        if self._dist == "debian":
            self.DHCPSVC = "isc-dhcp-server"
            self.DHCPPKG = "isc-dhcp-server"
            self.PIPPKG = "python3-pip"
            self.DHCPLEASES = "/var/lib/dhcp/dhcpd.leases"

    def service_control(self, cmd, service):
        """Start / stop services"""
        if self._systemd:
            cli_cmd = ["sudo", "systemctl", cmd, service]
        else:
            cli_cmd = ["sudo", "service", service, cmd]

        subprocess.run(cli_cmd, capture_output=False, check=False)

    def install_pkg(self, pkg):
        """Install Linux packages"""
        cli_cmd = ["sudo", self._pkgmgr, "install", "-y", pkg]
        print(f"\n{'#'*25}\n")
        subprocess.run(cli_cmd, capture_output=False, check=False)

def interceptor(afile, raddress, rport):
    """Top level function for TFTP dynamic files"""
    log.info("Checking the cache")
    cached = cache.get(afile, raddress)
    if cached:
        return cached

    log.info("Cache returned None. Running cfact.lookup procedure")
    lookup = cfact.lookup(afile, raddress)
    log.info("cfact.lookup returned (%s)", lookup)
    if lookup:
        log.info("Returning ztp_dyn_file instantiated object")
        zfile = ztp_dyn_file(afile, raddress, rport)
        cache.store(afile, raddress, zfile)
        return zfile

    log.info("interceptor: Returning None")
    return None


class file_cache:
    """
    Class to cache generated file objects to prevent multiple rapid
    hits to the ZTP process: reducing logging
    """
    def __init__(self):
        self.timeout = config.running["file-cache-timeout"]
        self._cache_list = []
        self._cache = {}
        self.mthread = threading.Thread(target=self._maintenance)
        self.mthread.daemon = True
        self.mthread.start()

    def store(self, filename, ipaddr, fileobj):
        """Cache function"""
        if self.timeout == 0:
            log.info("Caching set to 0. Declining caching.")
        else:
            data = {str(time.time()): {"filename": filename, "ipaddr": ipaddr, "file": fileobj}}
            log.info("Storing %s", str(data))
            self._cache.update(data)

    def get(self, filename, ipaddr):
        """Cache function"""
        currenttime = time.time()
        for entry, item in self._cache.items():
            if filename == item["filename"] and ipaddr == item["ipaddr"]:
                log.info(
                    "File (%s) requested by (%s) found in cache.",
                    filename, ipaddr
                )
                if currenttime - float(entry) < self.timeout:
                    log.info("Not timed out. Set cursor to 0 and return.")
                    item["file"].position = 0
                    return item["file"]

                log.info("Timed out. Deleting from cache. Returning None")
                del self._cache[entry]
                return None

        log.info("File (%s) requested by (%s) not in cache", filename, ipaddr)
        return None

    def _maintenance(self):
        thread = threading.Thread(target=self._maintain_cache)
        thread.daemon = True
        thread.start()
        while True:
            time.sleep(1)
            if not thread.is_alive():
                thread = threading.Thread(target=self._maintain_cache)
                thread.daemon = True
                thread.start()

    def _maintain_cache(self):
        while True:
            time.sleep(1)
            currenttime = time.time()
            for entry in list(self._cache):
                if currenttime - float(entry) > self.timeout:
                    log.info("Timing out and deleting %s:%s", entry, self._cache[entry])
                    del self._cache[entry]


class ztp_dyn_file:
    """
    Dynamic file object: instantiated by the tftpy server to generate TFTP
    files
    """
    closed = True
    position = 0
    def __init__(self, afile, raddress, rport, data=None, track=True):
        self.filename = afile
        self.name = afile
        self.ipaddr = raddress
        self.port = rport
        self.track = track
        if self.track:
            tracking.files.append(self)
        log.info("Instantiated as (%s)", str(self))
        if not data:
            self.data = cfact.request(afile, raddress)
        else:
            self.data = data
        self.__len__ = self.len
        log.info("File size is %s bytes", len(self.data))

    def tell(self):
        """Dynamic file function"""
        log.debug("Returning (%s)", str(self.position))
        return self.position

    def len(self):
        """Dynamic file function"""
        if len(self.data)-self.position < 1:
            return 0
        return len(self.data)-self.position

    def read(self, size):
        """Dynamic file function"""
        start = self.position
        end = self.position + size
        result = str(self.data[start:end])
        self.position = end
        if self.track:
            tracking.report({
                "ipaddr": self.ipaddr,
                "filename": self.filename,
                "port": self.port,
                "position": self.position,
                "source": "ztp_dyn_file",
                "file": self})
        return result

    def seek(self, arg1, arg2):
        """Dynamic file function"""
        log.info("Called with args (%s) and (%s)", str(arg1), str(arg2))

    def close(self):
        """Dynamic file function"""
        if not self.closed:
            log.info("File closing.")
        else:
            log.info("Called again from cache.")
        self.closed = True

class config_factory:
    """
    Configuration factory: The main program which creates TFTP files based on
    the ZTP configuration
    """
    def __init__(self):
        self.state = {}
        self.snmprequests = {}
        try:
            self.basefilename = config.running["initialfilename"]
            self.imagediscoveryfile = config.running["imagediscoveryfile"]
            self.basesnmpcom = config.running["community"]
            self.snmpoid = config.running["snmpoid"]
            self.baseconfig = config.running["starttemplate"]["value"]
            self.uniquesuffix = config.running["suffix"]
            self.templates = config.running["templates"]
            self.keyvalstore = config.running["keyvalstore"]
            self.associations = config.running["associations"]
        except KeyError as e:
            log.warning("Config file missing key: %s", e)

    def _check_supression(self, ipaddr):
        log.debug("Checking for image download supression for IP (%s)", ipaddr)
        timeout = config.running["image-supression"]
        for session in tracking.status:
            timestamp = session
            filename = tracking.status[session]["filename"]
            sesip = tracking.status[session]["ipaddr"]
            if filename == config.running["imagediscoveryfile"]:
                if sesip == ipaddr:
                    if time.time()-float(timestamp) < timeout:
                        log.debug("Previous session detected %s seconds ago "
                            "(within %s seconds). Supressing upgrade.",
                            time.time()-float(timestamp), timeout)
                        return True
        log.debug("Previous session not detected within %s seconds.", timeout)
        return False

    def lookup(self, filename, ipaddr):
        """Config function"""
        log.info("Checking filename (%s) and IP (%s)", filename, ipaddr)
        tempid = filename.replace(self.uniquesuffix, "")
        if (self.uniquesuffix in filename) and (filename != self.basefilename):
            log.info("TempID is (%s)", tempid)
            log.info("Current SNMP Requests: %s", list(self.snmprequests))

        if filename == self.basefilename:
            log.info("Requested filename matches initialfilename. Returning True")
            return True

        if filename == self.imagediscoveryfile:
            log.info("Requested filename matches the imagediscoveryfile")
            log.info("##########IOS UPGRADE ABOUT TO BEGIN!!!##########")
            return True

        # If the filname contains the suffix and it has an entry in the snmp request list
        if self.uniquesuffix in filename and tempid in list(self.snmprequests):
            log.info("Seeing the suffix in the filename and the TempID in the SNMPRequests")
            # If the snmprequest has completed
            if self.snmprequests[tempid].complete:
                log.info("The SNMP request is showing as completed")
                for response in self.snmprequests[tempid].responses:
                    # If the snmp id response is a configured IDArray or keystore
                    if self.id_configured(self.snmprequests[tempid].responses[response]):
                        log.info("Target ID is in the Keystore or an IDArray")
                        return True
                # If there is a default keystore configured
                if self.default_lookup():
                    log.info("Target ID is NOT in the Keystore or an IDArray, but a default is configured")
                    return True
            # If there is a default keystore configured
            elif self.default_lookup():
                log.info("Target ID is NOT in the Keystore or an IDArray, but a default is configured")
                return True

        if "ztp-" in tempid.lower():
            log.info("Creating new SNMP request for %s: %s", str(tempid), str(ipaddr))
            self.create_snmp_request(tempid, ipaddr)

        return False

    def default_lookup(self):
        """Config function"""
        log.info("Checking if a default-keystore is configured and ready")
        if config.running["default-keystore"]:  # If a default keystore ID is set
            kid = config.running["default-keystore"]
            log.info("A default keystore ID (%s) is configured", kid)
            if self.get_keystore_id({"default-keystore-test": kid}, silent=True):
                return kid
            log.info("Keystore (%s) does not exist. Nothing to return", kid)
        else:
            log.info("Default-keystore set to none. Returning none")
        return False

    def id_configured(self, serial):
        """Config function"""
        if serial in list(config.running["keyvalstore"]):
            return True

        arraykeys = []
        for array in config.running["idarrays"]:
            for iden in config.running["idarrays"][array]:
                arraykeys.append(iden)
        if serial in arraykeys:
            return True

        if serial in list(external_keystores.data["keyvalstore"]):
            return True

        arraykeys = []
        for array in external_keystores.data["idarrays"]:
            for iden in external_keystores.data["idarrays"][array]:
                arraykeys.append(iden)
        if serial in arraykeys:
            return True

        return False

    def request(self, filename, ipaddr, test=False):
        """Config function"""
        log.info("Called with filename (%s) and IP (%s)", filename, ipaddr)
        if filename == self.basefilename:
            log.info("Filename (%s) matches the configured initialfilename", self.basefilename)
            tempid = self._generate_name()
            log.info("Generated a TempID with cfact._generate_name: (%s)", tempid)
            if not test:
                self.create_snmp_request(tempid, ipaddr)
                tracking.provision({
                    "Temp ID": tempid,
                    "IP Address": ipaddr,
                    "Matched Keystore": None,
                    "Status": "Incomplete",
                    "Real IDs": None,
                    "MAC Address": None,
                    "Timestamp": str(time.time())
                    })
            log.info("Generated a SNMP Request with TempID (%s) and IP (%s)", tempid, ipaddr)
            result = self.merge_base_config(tempid)
            log.info("Returning the below initial config to TFTPy:\n%s\n%s\n%s", "#"*25, result, "#"*25)
            self.send_tracking_update(ipaddr, filename, len(result))
            return result

        if filename == self.imagediscoveryfile:
            log.debug("Filename (%s) matches the configured imagediscoveryfile", filename)
            if self._check_supression(ipaddr):
                result = "Image_Download_Supressed"
                self.send_tracking_update(ipaddr, filename, len(result))
                return result

            result = config.running["imagefile"]
            log.info("Returning the value of the imagefile setting (%s)", result)
            self.send_tracking_update(ipaddr, filename, len(result))
            return result

        log.info("Filename (%s) does NOT match the configured initial filename", filename)
        tempid = filename.replace(self.uniquesuffix, "")
        log.info("Stripped filename to TempID (%s)", tempid)
        if config.running["delay-keystore"]:
            delay = float(config.running["delay-keystore"])
            log.info("Delaying keystore loopup for (%s) milliseconds", config.running["delay-keystore"])
            time.sleep(delay/1000)

        if self.uniquesuffix in filename and tempid in list(self.snmprequests):
            log.info("Seeing the suffix in the filename and the TempID in the SNMP Requests")
            if self.snmprequests[tempid].complete:
                log.info("SNMP Request says it has completed")
                identifiers = self.snmprequests[tempid].responses
                log.info("SNMP request returned target ID (%s)", identifiers)
                if not test:
                    tracking.provision({
                        "Temp ID": tempid,
                        "IP Address": ipaddr,
                        "Matched Keystore": None,
                        "Status": "Processing",
                        "Real IDs": identifiers,
                        "MAC Address": None,
                        "Timestamp": time.time()
                        })
                keystoretup = self.get_keystore_id(identifiers)
                if keystoretup:
                    keystoreid, iden = keystoretup
                else:
                    keystoreid = None
                    iden = None
                log.info("Keystore ID Lookup returned (%s)", keystoreid)
                snmpinfo = dict(identifiers)
                snmpinfo.update({"matched": iden})
                if keystoreid:
                    result, kvals = self.merge_final_config(keystoreid, snmpinfo)
                    if config.running["logging"]["merged-config-to-mainlog"] == "enable":
                        log.info("Returning the below config to TFTPy:\n%s\n%s\n%s", "#"*25, result, "#"*25)
                    else:
                        log.info("Returning merged config to TFTPy")
                    self.log_merged_config_file(result, kvals, {
                        "keystore_id": keystoreid,
                        "ipaddr": ipaddr,
                        "epoch_timestamp": time.time(),
                        "local_timestamp": time.strftime('%Y-%m-%d-%H:%M:%S', time.localtime(time.time())),
                        "local_year": time.strftime('%Y', time.localtime(time.time())),
                        "local_month": time.strftime('%m', time.localtime(time.time())),
                        "local_day": time.strftime('%d', time.localtime(time.time())),
                        "local_hour": time.strftime('%H', time.localtime(time.time())),
                        "local_minute": time.strftime('%M', time.localtime(time.time())),
                        "local_second": time.strftime('%S', time.localtime(time.time())),
                        "temp_id": tempid
                    })
                    self.send_tracking_update(ipaddr, filename, len(result))
                    if not test:
                        tracking.provision({
                            "Temp ID": tempid,
                            "IP Address": ipaddr,
                            "Matched Keystore": keystoreid,
                            "Status": "Complete",
                            "Real IDs": None,
                            "MAC Address": None,
                            "Timestamp": time.time()
                            })
                    return result

                log.info("SNMP request for (%s) returned an unknown ID, checking for default-keystore", self.snmprequests[tempid].host)
                default = self.default_lookup()
                if default:
                    log.info("default-keystore is configured. Returning default")
                    result, kvals = self.merge_final_config(default, snmpinfo)
                    if config.running["logging"]["merged-config-to-mainlog"] == "enable":
                        log.info("Returning the below config to TFTPy:\n%s\n%s\n%s", "#"*25, result, "#"*25)
                    else:
                        log.info("Returning merged config to TFTPy")
                    self.log_merged_config_file(result, kvals, {
                        "keystore_id": default,
                        "ipaddr": ipaddr,
                        "epoch_timestamp": time.time(),
                        "local_timestamp": time.strftime('%Y-%m-%d-%H:%M:%S', time.localtime(time.time())),
                        "local_year": time.strftime('%Y', time.localtime(time.time())),
                        "local_month": time.strftime('%m', time.localtime(time.time())),
                        "local_day": time.strftime('%d', time.localtime(time.time())),
                        "local_hour": time.strftime('%H', time.localtime(time.time())),
                        "local_minute": time.strftime('%M', time.localtime(time.time())),
                        "local_second": time.strftime('%S', time.localtime(time.time())),
                        "temp_id": tempid
                    })
                    self.send_tracking_update(ipaddr, filename, len(result))
                    if not test:
                        tracking.provision({
                            "Temp ID": tempid,
                            "IP Address": ipaddr,
                            "Matched Keystore": default,
                            "Status": "Complete",
                            "Real IDs": None,
                            "MAC Address": None,
                            "Timestamp": time.time()
                            })
                    return result
            else:
                log.info("SNMP request is not complete on host (%s), checking for default-keystore", self.snmprequests[tempid].host)
                default = self.default_lookup()
                if default:
                    log.info("default-keystore is configured. Returning default")
                    result, kvals = self.merge_final_config(default)
                    if config.running["logging"]["merged-config-to-mainlog"] == "enable":
                        log.info("Returning the below config to TFTPy:\n%s\n%s\n%s", "#"*25, result, "#"*25)
                    else:
                        log.info("Returning merged config to TFTPy")
                    self.log_merged_config_file(result, kvals, {
                        "keystore_id": default,
                        "ipaddr": ipaddr,
                        "epoch_timestamp": time.time(),
                        "local_timestamp": time.strftime('%Y-%m-%d-%H:%M:%S', time.localtime(time.time())),
                        "local_year": time.strftime('%Y', time.localtime(time.time())),
                        "local_month": time.strftime('%m', time.localtime(time.time())),
                        "local_day": time.strftime('%d', time.localtime(time.time())),
                        "local_hour": time.strftime('%H', time.localtime(time.time())),
                        "local_minute": time.strftime('%M', time.localtime(time.time())),
                        "local_second": time.strftime('%S', time.localtime(time.time())),
                        "temp_id": tempid
                    })
                    self.send_tracking_update(ipaddr, filename, len(result))
                    if not test:
                        tracking.provision({
                            "Temp ID": tempid,
                            "IP Address": ipaddr,
                            "Matched Keystore": default,
                            "Status": "Complete",
                            "Real IDs": None,
                            "MAC Address": None,
                            "Timestamp": time.time()
                            })
                    return result
        log.info("Nothing else caught. Returning None")
        return None

    def log_merged_config_file(self, filedata, keystore_data, other_args):
        """Config function"""
        if config.running["logging"]["merged-config-to-custom-file"] != "disable":
            newdict = dict(keystore_data)
            newdict.update(other_args)
            log.info("Creating custom log file name from variables:\n%s", json.dumps(newdict, indent=4))
            env = j2.Environment(loader=j2.FileSystemLoader('/'))
            template = env.from_string(config.running["logging"]["merged-config-to-custom-file"])
            newfile = template.render(newdict)
            log.info("Final merge log file is (%s)", newfile)
            directory, filename = os.path.split(newfile)
            if not directory or not filename:
                log.info("ERROR: Directory or Filename not present (dir=%s), (filename=%s)", directory, filename)
            elif os.path.isfile(newfile):
                log.info("File (%s) already exists. Appending", newfile)
                with open(newfile, "w", encoding="utf8") as f:
                    f.write(f"\n\n{filedata}\n\n")
            elif not os.path.isdir(directory):
                log.info("Creating new directory (%s)", directory)
                os.makedirs(directory)
                log.info("Writing to file (%s)", newfile)
                with open(newfile, "w", encoding="utf8") as f:
                    f.write(f"\n\n{filedata}\n\n")
            else:
                log.info("Directory (%s) already exists", directory)
                log.info("Writing to file (%s)", newfile)
                with open(newfile, "w", encoding="utf8") as f:
                    f.write(f"\n\n{filedata}\n\n")

    def send_tracking_update(self, ipaddr, filename, filesize):
        """Config function"""
        tracking.report({
            "ipaddr": ipaddr,
            "filename": filename,
            "filesize": filesize,
            "port": None,
            "position": None,
            "source": "config_factory"})

    def create_snmp_request(self, tempid, ipaddr):
        """Config function"""
        newquery = snmp_query(ipaddr, self.basesnmpcom, self.snmpoid)
        self.snmprequests.update({tempid: newquery})

    def _generate_name(self):
        timeint = int(str(time.time()).replace(".", ""))
        timehex = hex(timeint)
        hname = timehex[2:12].upper()
        return f"ZTP-{hname}"

    def merge_base_config(self, tempid):
        """Config function"""
        env = j2.Environment(loader=j2.FileSystemLoader('/'))
        template = env.from_string(self.baseconfig)
        return template.render(autohostname=tempid, community=self.basesnmpcom)

    def merge_final_config(self, keystoreid, snmpinfo=None):
        """Config function"""
        if keystoreid in config.running["keyvalstore"]:
            path = config.running
        else:
            path = external_keystores.data
        templatedata = self.get_template(keystoreid)
        env = j2.Environment(loader=j2.FileSystemLoader('/'))
        template = env.from_string(templatedata)
        vals = self.pull_keystore_values(path, keystoreid)
        if snmpinfo:
            vals.update({"snmpinfo": snmpinfo})
        vals = self._global_keystore_merge(vals)
        log.info("Merging with values:\n%s", json.dumps(vals, indent=4))
        return (template.render(vals), vals)

    def get_keystore_id(self, idens, silent=False):
        """Config function"""
        for identifier in idens:
            identifier = idens[identifier]
            if not silent:
                log.info("Checking Keystores and IDArrays for (%s)", identifier)
                log.info("Checking Keystore names for (%s)", identifier)

            if identifier in list(config.running["keyvalstore"]):
                if not silent:
                    log.info("ID (%s) resolved directly to a keystore", identifier)
                return (identifier, identifier)

            if not silent:
                log.info("ID (%s) not found in keystore names, checking local IDArrays", identifier)
            for arrayname in list(config.running["idarrays"]):
                if identifier in config.running["idarrays"][arrayname]:
                    if not silent:
                        log.info("ID '%s' resolved to arrayname '%s'", identifier, arrayname)
                    if arrayname in list(config.running["keyvalstore"]):
                        log.info("Keystore with name '%s' has been found", arrayname)
                        return (arrayname, identifier)

                    if arrayname in list(external_keystores.data["keyvalstore"]):
                        log.info("Keystore with name '%s' has been found in an external-keystore", arrayname)
                        return (arrayname, identifier)
                    log.info("A keystore matching arrayname '%s' cannot be found. Discarding IDArray match", arrayname)

            if not silent:
                log.info("ID (%s) not found in local IDArrays, checking external Keystore names", identifier)
            if identifier in list(external_keystores.data["keyvalstore"]):
                if not silent:
                    log.info("ID (%s) resolved directly to an external-keystore", identifier)
                return (identifier, identifier)

            if not silent:
                log.info("ID (%s) not found in external Keystore names, checking external IDArrays", identifier)
            for arrayname in list(external_keystores.data["idarrays"]):
                if identifier in external_keystores.data["idarrays"][arrayname]:
                    if not silent:
                        log.info("ID '%s' resolved to arrayname '%s' in an external-keystore", identifier, arrayname)
                    return (arrayname, identifier)

            if not silent:
                log.info("ID (%s) not found in external IDArrays. ID Lookup failed!", identifier)
        return None

    def get_template(self, identity):
        """Config function"""
        log.info("Looking up association for identity (%s)", identity)
        response = False
        for association in self.associations:
            if identity == association:
                templatename = self.associations[association]
                log.info("Found associated template (%s)", templatename)
                if templatename in self.templates:
                    log.info("Template (%s) exists in local config. Returning", templatename)
                    response = self.templates[templatename]["value"]
                elif templatename in external_templates.templates:
                    log.info("Template (%s) exists as an external-template. Returning", templatename)
                    response = external_templates.templates[templatename]
                else:
                    log.info("Template (%s) does not exist. Checking for default-template", templatename)
        if not response:
            for association in external_keystores.data["associations"]:
                if identity == association:
                    templatename = external_keystores.data["associations"][association]
                    log.info("Found associated template (%s) in an external keystore", templatename)
                    if templatename in self.templates:
                        log.info("Template (%s) exists in local config. Returning", templatename)
                        response = self.templates[templatename]["value"]
                    elif templatename in external_templates.templates:
                        log.info("Template (%s) exists as an external-template. Returning", templatename)
                        response = external_templates.templates[templatename]
                    else:
                        log.info("Template (%s) does not exist. Checking for default-template", templatename)
        if not response:
            if config.running["default-template"]:
                log.info("Default-template is pointing to (%s)", config.running["default-template"])
                templatename = config.running["default-template"]
                if templatename in self.templates:
                    log.info("Template (%s) exists in local config. Returning", templatename)
                    response = self.templates[templatename]["value"]
                elif templatename in external_templates.templates:
                    log.info("Template (%s) exists as an external-template. Returning", templatename)
                    response = external_templates.templates[templatename]
                else:
                    log.info("Template (%s) does not exist. Checking for default-template", templatename)
            else:
                log.info("Default-template is set to None")
        return response

    def merge_test(self, iden, template):
        """Config function"""
        idtup = self.get_keystore_id({"Merge Test":iden})
        if not idtup:
            log.info("ID '%s' cannot be found!", iden)
            log.info("To check for usage of a default keystore use: ztp request default-keystore-test")
            return
        identity, _ = idtup

        if identity in config.running["keyvalstore"]:
            path = config.running
        else:
            path = external_keystores.data

        if not identity:
            log.info("ID '%s' does not exist in keystore!", iden)
        else:
            ast = ""
            j2template = ""
            if template == "final":
                templatedata = self.get_template(identity)
                if not templatedata:
                    log.info("No tempate associated with identity %s", iden)
                    sys.exit()
                else:
                    env = j2.Environment(loader=j2.FileSystemLoader('/'))
                    j2template = env.from_string(templatedata)
                    ast = env.parse(templatedata)
            elif template == "initial":
                env = j2.Environment(loader=j2.FileSystemLoader('/'))
                j2template = env.from_string(self.baseconfig)
                ast = env.parse(self.baseconfig)
            templatevarlist = list(meta.find_undeclared_variables(ast))
            varsmissing = False
            missingvarlist = []
            for var in templatevarlist:
                if var not in path["keyvalstore"][identity]:
                    varsmissing = True
                    missingvarlist.append(var)
            if varsmissing:
                print("\nSome variables in jinja template do not exist in keystore:")
                for var in missingvarlist:
                    print(f"\t-{var}")
                print("\n")
            kvalues = self.pull_keystore_values(path, identity)
            snmpinfo = {"matched": "FAKEMATCHEDSERIAL"}
            for oid in config.running["snmpoid"]:
                snmpinfo.update({oid: f"{oid}_FAKESERIAL"})
            kvalues.update({"snmpinfo": snmpinfo})
            print(f"{'#'*30}\nMerging with values:\n")
            print(json.dumps(kvalues, indent=4))
            print('#'*30)
            print(j2template.render(kvalues))
            print('#'*30)

    def pull_keystore_values(self, path, keystore_id):
        """Config function"""
        if (keystore_id not in path["idarrays"]) and (keystore_id not in list(config.running["idarrays"])):
            return self._global_keystore_merge(path["keyvalstore"][keystore_id])

        log.info("Inserting IDArray keys")
        base_vals = dict(path["keyvalstore"][keystore_id])
        # Grab values from selected path first
        if keystore_id in path["idarrays"]:
            ida_vals = path["idarrays"][keystore_id]
        else:  # Otherwise grab from local config
            ida_vals = config.running["idarrays"][keystore_id]
        # If it doesn't exist at all, inject it
        if "idarray" not in base_vals:
            base_vals.update({"idarray": ida_vals})
        # It it exists but is empty
        elif not base_vals["idarray"]:
            # Replace empty data with the local data
            base_vals.update({"idarray": ida_vals})
        index = 1
        for value in ida_vals:
            key = f"idarray_{index}"
            if key not in base_vals:
                base_vals.update({key: value})
            index += 1
        return self._global_keystore_merge(base_vals)

    def _global_keystore_merge(self, ksdata):
        keystoredata = dict(ksdata)
        log.info("Checking if a global-keystore is configured and ready...")
        # If a global keystore ID is set
        if config.running["global-keystore"]:
            kid = config.running["global-keystore"]
            log.info("A global-keystore is configured (%s), checking if it exists in local config", kid)
            if kid in config.running["keyvalstore"]:
                log.info("Global keystore exists in local config. Adding and returning")
                keystoredata[kid] = config.running["keyvalstore"][kid]
                return keystoredata

            if kid in external_keystores.data["keyvalstore"]:
                log.info("Global keystore exists in external keystore. Returning")
                keystoredata[kid] = external_keystores.data["keyvalstore"][kid]
                return keystoredata

            log.info("Global keystore doesn't exist. Returning keystore data unchanged")
            return keystoredata

        log.info("Global-keystore configured as none. Discarding")
        return keystoredata


class snmp_query:
    """
    SNMP Querying object: It is instantiated by the config_factory when the
    initial template is pulled down. A thread is spawned which continuously
    tries to query the ID of the switch. Once successfully queried, the
    querying object retains the real ID of the switch which is mapped to a
    keystore ID when the final template is requested
    """
    def __init__(self, host, community, oids, timeout=30):
        self.complete = False
        self.status = "starting"
        self.responses = {}
        self.host = host
        self.community = community
        self.oids = oids
        self.timeout = timeout
        self.threads = []
        #self._start()
        self.thread = threading.Thread(target=self._start)
        self.thread.daemon = True
        self.thread.start()

    def _start(self):
        for oid in self.oids:
            thread = threading.Thread(target=self._query_worker, args=(oid, self.oids[oid]))
            thread.daemon = True
            thread.start()
            self.threads.append(thread)

    def _watch_threads(self):
        loop = True
        while loop:
            alldead = True
            for thread in self.threads:
                if thread.isAlive():
                    alldead = False
            if alldead:
                loop = False

    def _query_worker(self, oidname, oid):
        starttime = time.time()
        self.status = "running"
        log.info("SNMP Query - Host: %s / OID: %s", self.host, oidname)
        while not self.complete:
            response = asyncio.run(self._get_oid(oid))
            # response will be oid data or None
            if response:
                self.responses.update({oidname: response})
                self.status = "success"
                self.complete = True
                log.info("SNMP Response - Host: %s / OID: %s / Data: %s", self.host, oidname, response)
            else:
                self.status = "retrying"
                log.info("SNMP Timeout - Host: %s / OID: %s", self.host, oidname)

            if (time.time() - starttime) > self.timeout:
                self.status = "failed"
                log.info("SNMP Expired - Host: %s / OID: %s", self.host, oidname)
                break

            time.sleep(0.1)

    async def _get_oid(self, oid):
        iterator = psa.get_cmd(
            psa.SnmpEngine(),
            psa.CommunityData(self.community, mpModel=1),
            await psa.UdpTransportTarget.create((self.host, 161)),
            psa.ContextData(),
            psa.ObjectType(psa.ObjectIdentity(oid)),
        )
        _, _, _, varBinds = await iterator

        psa.SnmpEngine().close_dispatcher()
        return str(varBinds[0][1]) if varBinds else None


class config_manager:
    """
    Configuration Manager: handles publishing of and changes to the ZTP
    configuration input by the administrator
    """
    def __init__(self):
        self.sections = [
        {"name": "dhcpd", "function": self.show_config_dhcpd},
        {"name": "template", "function": self.show_config_template},
        {"name": "keystore", "function": self.show_config_keystore},
        {"name": "idarray", "function": self.show_config_idarray},
        {"name": "association", "function": self.show_config_association},
        {"name": "integration", "function": self.show_config_integration}
        ]
        log.info("Initializing configuration manager...")
        self.configfile = self._get_config_file()
        self._publish()

    def _get_config_file(self):
        configfilename = "ztp.cfg"
        pathlist = ["/etc/ztp", os.getcwd()]
        for path in pathlist:
            filepath = path + "/" + configfilename
            if os.path.isfile(filepath):
                return filepath
        return None

    def _publish(self):
        if self.configfile:
            with open(self.configfile, "r", encoding="utf8") as f:
                self.rawconfig = f.read()
            self.running = json.loads(self.rawconfig)
            self.suffix = self.running["suffix"]
            self.templates = self.running["templates"]
            self.keyvalstore = self.running["keyvalstore"]
            self.initialfilename = self.running["initialfilename"]
            self.community = self.running["community"]
            self.snmpoid = self.running["snmpoid"]
            self.starttemplate = self.running["starttemplate"]
            self.associations = self.running["associations"]
            log.info("Configuration loaded from '%s'", self.configfile)
        else:
            print("No Config File Found! Please install app!")
            log.warning("No Config File Found! Please install app!")

    def load_external(self):
        """Config function"""
        if self.configfile:
            if "external-keystores" in self.running:
                external_keystores.load()
            if "external-templates" in self.running:
                external_templates.load()

    def save(self):
        """Config function"""
        rawconfig = json.dumps(self.running, indent=4, sort_keys=True)
        try:
            with open(self.configfile, "w", encoding="utf8") as f:
                f.write(rawconfig)
        except PermissionError:
            print("CHANGE ABORTED: Error writing config. Try 'sudo'")

    def set(self, args):
        """Config function"""
        setting = args[2]
        value = args[3]
        exceptions = ["keyvalstore", "starttemplate"]
        # PSC - probably better using 'match...case' available in python 3.10
        if setting in exceptions:
            print("Cannot configure this way")

        elif setting == "snmpoid":
            self.running[setting].update({value: args[4]})
            self.save()

        elif setting == "integration":
            self.set_integration(args[3], args[4], args[5])

        elif setting == "external-keystore":
            self.set_external_keystore(args[3], args[4], args[5])

        elif setting in ["template", "initial-template"]:
            if setting == "initial-template":
                print(f"Enter each line of the template ending with '{args[3]}' on a line by itself")
                newtemplate = self.multilineinput(args[3])
                self.running["starttemplate"] = {"delineator":args[3], "value": newtemplate}

            elif setting == "template":
                print(f"Enter each line of the template ending with '{args[4]}' on a line by itself")
                newtemplate = self.multilineinput(args[4])
                if "templates" not in list(self.running):
                    self.running.update({"templates": {}})
                self.running["templates"].update({value:{}})
                self.running["templates"][value]["value"] = newtemplate
                self.running["templates"][value]["delineator"] = args[4]
            self.save()

        elif setting == "external-template":
            self.set_external_template(args[3], args[4], args[5])

        elif setting == "keystore":
            self.set_keystore(args[3], args[4], args[5] )

        elif setting == "idarray":
            self.set_idarray(value, args[4:])

        elif setting == "association":
            iden = args[4]
            template = args[6]
            self.set_association(iden, template)

        elif setting in ["default-keystore", "default-template", "global-keystore"]:
            if value.lower() == "none":
                value = None
            self.running[setting] = value
            self.save()

        elif setting in ["image-supression", "file-cache-timeout", "delay-keystore"]:
            try:
                self.running[setting] = int(value)
                self.save()
            except ValueError:
                print("Must be an integer!")

        elif setting == "dhcpd-option":
            self.set_dhcpd_options(args)

        elif setting == "dhcpd":
            self.set_dhcpd(args)

        elif setting == "logging":
            self.set_logging(args[3], args[4])

        else:
            if setting in list(self.running):
                self.running[setting] = value
                self.save()
            else:
                print("Unknown Setting!")

    def clear(self, args):
        """Config function"""
        setting = args[2]
        iden = args[3]
        if setting == "keystore":
            key = args[4]
            if iden not in list(self.running["keyvalstore"]):
                print(f"ID does not exist in keystore: {iden}")
            else:
                if key == "all":
                    del self.running["keyvalstore"][iden]
                else:
                    if key not in list(self.running["keyvalstore"][iden]):
                        print(f"Key does not exist under ID {iden}: {key}")
                    else:
                        del self.running["keyvalstore"][iden][key]
                        # No keys left
                        if self.running["keyvalstore"][iden] == {}:
                            del self.running["keyvalstore"][iden]

        elif setting == "integration":
            key = args[4]
            if iden not in list(self.running["integrations"]):
                print(f"Integration ({iden}) does not exist!")
            else:
                if key == "all":
                    del self.running["integrations"][iden]
                else:
                    if key not in list(self.running["integrations"][iden]):
                        print(f"Key ({iden}) does not exist under integration ({key})")
                    else:
                        del self.running["integrations"][iden][key]
                        # No keys left
                        if self.running["integrations"][iden] == {}:
                            del self.running["integrations"][iden]

        elif setting == "external-keystore":
            key = args[4]
            if iden not in list(self.running["external-keystores"]):
                print(f"External-keystore ({iden}) does not exist!")
            else:
                if key == "all":
                    del self.running["external-keystores"][iden]
                else:
                    if key not in list(self.running["external-keystores"][iden]):
                        print(f"Key ({iden}) does not exist under external-keystore ({key})")
                    else:
                        del self.running["external-keystores"][iden][key]
                        # No keys left
                        if self.running["external-keystores"][iden] == {}:
                            del self.running["external-keystores"][iden]

        elif setting == "idarray":
            if iden not in list(self.running["idarrays"]):
                print(f"ID does not exist in the idarrays: {iden}")
            else:
                del self.running["idarrays"][iden]

        elif setting == "snmpoid":
            if self.running["snmpoid"] == {}:
                print("No SNMP OID's are currently configured")
            elif iden not in list(self.running["snmpoid"]):
                print(f"snmpoid '{iden}' is not currently configured")
            else:
                del self.running["snmpoid"][iden]

        elif setting == "template":
            if "templates" not in list(self.running):
                print("No templates are currently configured")
            elif iden not in list(self.running["templates"]):
                print(f"Template '{iden}' is not currently configured")
            else:
                del self.running["templates"][iden]

        elif setting == "external-template":
            if iden not in self.running["external-templates"]:
                print(f"External-template '{iden}' is not currently configured")
            else:
                del self.running["external-templates"][iden]

        elif setting == "association":
            if "associations" not in list(self.running):
                print("No associations are currently configured")
            elif iden not in list(self.running["associations"]):
                print(f"Association '{iden}' is not currently configured")
            else:
                del self.running["associations"][iden]

        elif setting == "dhcpd":
            if "dhcpd" not in list(self.running):
                print("No DHCP scopes are currently configured")
            elif iden not in list(self.running["dhcpd"]):
                print(f"DHCP Scope '{iden}' is not currently configured")
            else:
                del self.running["dhcpd"][iden]

        elif setting == "dhcpd-option":
            if "dhcpd-options" not in list(self.running):
                print("No DHCP options are currently configured")
            elif iden not in list(self.running["dhcpd-options"]):
                print(f"DHCP Option '{iden}' is not currently configured")
            else:
                del self.running["dhcpd-options"][iden]

        else:
            print("Unknown Setting!")
        self.save()

    def multilineinput(self, ending):
        """Config function"""
        result = ""
        for line in iter(input, ending):
            result += line+"\n"
        return result[0:len(result)-1]

    def set_integration(self, iden, key, value):
        """Config function"""
        if key == "type":
            if value not in integration_main.mods:
                print(f"Integration type ({value}) not recognized or allowed")
                sys.exit()
        if iden in list(self.running["integrations"]):
            self.running["integrations"][iden].update({key: value})
        else:
            self.running["integrations"].update({iden: {key: value}})
        self.save()

    def set_external_keystore(self, iden, key, value):
        """Config function"""
        if key == "type":
            if value not in external_keystore_main.mods:
                print(f"External-keystore type ({value}) not recognized or allowed")
                sys.exit()
        if iden in list(self.running["external-keystores"]):
            self.running["external-keystores"][iden].update({key: value})
        else:
            self.running["external-keystores"].update({iden: {key: value}})
        self.save()

    def set_external_template(self, iden, setting, value):
        """Config function"""
        if setting == "file":
            if iden in list(self.running["external-templates"]):
                self.running["external-templates"][iden].update({"file": value})
            else:
                self.running["external-templates"].update({iden: {"file": value}})
        self.save()

    def set_keystore(self, iden, keyword, value):
        """Config function"""
        try:
            value = json.loads(value)
        except ValueError:
            pass
        if iden in list(self.running["keyvalstore"]):
            self.running["keyvalstore"][iden].update({keyword: value})
        else:
            self.running["keyvalstore"].update({iden: {keyword: value}})
        self.save()

    def set_idarray(self, arrayname, idlist):
        """Config function"""
        if arrayname in list(self.running["idarrays"]):
            self.running["idarrays"][arrayname] = idlist
        else:
            self.running["idarrays"].update({arrayname: idlist})
        self.save()

    def set_association(self, iden, template):
        """Config function"""
        if "associations" not in list(self.running):
            self.running.update({"associations": {}})
        self.running["associations"].update({iden: template})
        self.save()
    dhcp_option_types = [
        "string",
        "ip-address",
        "int32",
        "domain-list",
        "domain-name"
    ]

    def set_dhcpd_options(self, args):
        """Config function"""
        try:
            code = int(args[5])
            if code > 254 or code < 1:
                print("ERROR: Code must be integer between 1-254")
                sys.exit()
        except ValueError:
            print("ERROR: Code must be integer between 1-254")
        if args[7] not in self.dhcp_option_types:
            print(f"ERROR: Option type not valid. Accepted options are ({self.dhcp_option_types})")
            sys.exit()
        self.running["dhcpd-options"].update({args[3]: {"type": args[7], "code": int(args[5])}})
        self.save()

    def set_dhcpd(self, args):
        """Config function"""
        if len(args) < 6:
            print("ERROR: Incomplete Command!")
            sys.exit()
        scope = args[3]
        setting = args[4]
        value = args[5]
        checks = {
            "subnet": self.is_net,
            "first-address": self.is_ip,
            "last-address": self.is_ip,
            "gateway": self.is_ip,
            "domain-name": self.make_true,
            "lease-time": self.is_num,
            "imagediscoveryfile-option": self.make_true
        }
        # Build Path
        if "dhcpd" not in list(self.running):
            self.running.update({"dhcpd": {}})
        if scope not in self.running["dhcpd"]:
            print("INFO: New scope creation detected. Adding a few commands automatically")
            scopedict = {}
            cmds = []
            # Get current unicast IPv4 interface addresses
            ips = self.filter_ips(self.get_addresses())
            if len(ips) == 1:
                myip = ips[0][1]
                print(f"INFO: Detected ZTP server IP: {myip}")
                cmds.append(f"ztp set dhcpd {scope} ztp-tftp-address {myip}")
                scopedict.update({"ztp-tftp-address": myip})
            else:
                print(f"INFO: Could not detect ZTP server IP. To set IP for this scope, use: ztp set dhcpd {scope} ztp-tftp-address <ip-address>")
            cmds.append(f"ztp set dhcpd {scope} lease-time 3600")
            cmds.append(f"ztp set dhcpd {scope} imagediscoveryfile-option enable")
            scopedict.update({"imagediscoveryfile-option": "enable", "lease-time": 3600})
            self.running["dhcpd"].update({scope: scopedict})
            for cmd in cmds:
                print(f"    Injecting Command: {cmd}")

        if setting in checks:
            check = checks[setting](value)
            if check is True:
                self.running["dhcpd"][scope].update({setting: value})
            else:
                print(check)
        elif setting == "dns-servers":
            value = ", ".join(args[5:])
            self.running["dhcpd"][scope].update({setting: value})
        elif setting in self.running["dhcpd-options"]:
            self.running["dhcpd"][scope].update({setting: value})
        else:
            print("BAD COMMAND!")
        self.save()

    def is_ip(self, data):
        """Config function"""
        try:
            # Eval bool or exception
            result = isinstance(netaddr.IPAddress(data), netaddr.ip.IPAddress)
        except netaddr.core.AddrFormatError:
            result = False

        if result is False:
            return f"Input is not an IP Address: '{data}'"

        return result

    def is_net(self, data):
        """Config function"""
        try:
            # Eval bool or exception
            ipobj = netaddr.IPNetwork(data)
            result = str(ipobj.cidr) == data
        except netaddr.core.AddrFormatError:
            result = False

        if result is False:
            return f"Input is not a Network Address: '{data}'"

        return result

    def is_num(self, data):
        """Config function"""
        result = isinstance(data, int)
        if result is False:
            try:
                _ = int(data)
            except ValueError:
                return f"Input is not an integer: '{data}'"
        return True

    def make_true(self, data):
        """Config function"""
        _ = data
        return True

    def set_logging(self, setting, value):
        """Config function"""
        endis = ["enable", "disable"]
        if setting == "merged-config-to-mainlog":
            if value not in endis:
                print("ERROR: Only (enable|disable) are allowed")
            else:
                self.running["logging"][setting] = value
                self.save()
        elif setting == "merged-config-to-custom-file":
            self.running["logging"][setting] = value
            self.save()

    def show_config(self):
        """Config function"""
        cmdlist = []
        simplevals = ["suffix", "initialfilename", "community", "tftproot", "imagediscoveryfile", "file-cache-timeout"]
        for each in simplevals:
            cmdlist.append(f"ztp set {each} {self.running[each]}")

        for oid in self.running["snmpoid"]:
            cmdlist.append(f"ztp set snmpoid {oid} {self.running["snmpoid"][oid]}")

        info = self.running["logging"]["merged-config-to-mainlog"]
        log_merged_mainlog = f"ztp set logging merged-config-to-mainlog {info}"
        if self.running["logging"]["merged-config-to-custom-file"] == "disable":
            log_merged_customfile = "ztp set logging merged-config-to-custom-file disable"
        else:
            info = self.running["logging"]["merged-config-to-custom-file"]
            log_merged_customfile = f"ztp set logging merged-config-to-custom-file '{info}'"

        itempval = self.running["starttemplate"]["value"]
        itempdel = self.running["starttemplate"]["delineator"]
        itemp = f"ztp set initial-template {itempdel}\n{itempval}\n{itempdel}"

        templatetext = ""
        for template in self.running["templates"]:
            tempval = self.running["templates"][template]["value"]
            tempdel = self.running["templates"][template]["delineator"]
            templatetext += "#\n#\n#\n"
            templatetext += f"ztp set template {template} {tempdel}\n{tempval}\n{tempdel}"
            templatetext += f"\n#\n{'#'*55}\n#\n"

        idarraylist = []
        for arrayname in self.running["idarrays"]:
            command = f"ztp set idarray {arrayname}"
            for iden in self.running["idarrays"][arrayname]:
                command += f" {iden}"
            idarraylist.append(command)

        keylist = []
        for iden in self.running["keyvalstore"]:
            for key in self.running["keyvalstore"][iden]:
                value = self.running["keyvalstore"][iden][key]
                if not isinstance(value, str):
                    value = f"'{json.dumps(value)}'"
                else:
                    if " " in value:
                        value = f"'{value}'"
                keylist.append(f"ztp set keystore {iden} {key} {value}")
            keylist.append("#")

        intglist = []
        for iden in self.running["integrations"]:
            for key in self.running["integrations"][iden]:
                value = self.running["integrations"][iden][key]
                if not isinstance(value, str):
                    value = f"'{json.dumps(value)}'"
                else:
                    if " " in value:
                        value = f"'{value}'"
                intglist.append(f"ztp set integration {iden} {key} {value}")
            intglist.append("#")

        exkeystlist = []
        for iden in self.running["external-keystores"]:
            for key in self.running["external-keystores"][iden]:
                value = self.running["external-keystores"][iden][key]
                if key == "file":
                    value = f"'{value}'"
                exkeystlist.append(f"ztp set external-keystore {iden} {key} {value}")
            exkeystlist.append("#")

        extemplist = []
        for iden in self.running["external-templates"]:
            for key in self.running["external-templates"][iden]:
                value = self.running["external-templates"][iden][key]
                if key == "file":
                    value = f"'{value}'"
                extemplist.append(f"ztp set external-template {iden} {key} {value}")
            extemplist.append("#")

        associationlist = []
        for association in self.running["associations"]:
            template = self.running["associations"][association]
            associationlist.append(f"ztp set association id {association} template {template}")

        dkeystore = f"ztp set default-keystore {str(self.running["default-keystore"])}"
        gkeystore = f"ztp set global-keystore {str(self.running["global-keystore"])}"
        dtemplate = f"ztp set default-template {str(self.running["default-template"])}"
        imagefile = f"ztp set imagefile {str(self.running["imagefile"])}"
        imagesup = f"ztp set image-supression {str(self.running["image-supression"])}"
        delaykey = f"ztp set delay-keystore {str(self.running["delay-keystore"])}"

        dhcpoptlist = []
        for option in self.running["dhcpd-options"]:
            code = self.running["dhcpd-options"][option]["code"]
            typ = self.running["dhcpd-options"][option]["type"]
            dhcpoptlist.append(f"ztp set dhcpd-option {option} code {code} type {typ}")

        scopelist = []
        for scope in self.running["dhcpd"]:
            for option in self.running["dhcpd"][scope]:
                value = self.running["dhcpd"][scope][option]
                command = f"ztp set dhcpd {scope} {option} {value}"
                command = command.replace(",", "")
                scopelist.append(command)
            scopelist.append("#")
        scopelist = scopelist[:len(scopelist)-1] # Remove last '#'

        # Top section - General config and initial template
        configtext = f"{'#'*55}\n#\n#\n"
        for cmd in cmdlist:
            configtext += f"{cmd}\n"
        configtext += f"{log_merged_mainlog}\n"
        configtext += f"{log_merged_customfile}\n"
        configtext += "#\n#\n"
        configtext += itemp

        # Section - DHCP config
        configtext += f"\n#\n#\n{'#'*55}\n#\n#\n"
        for cmd in dhcpoptlist:
            configtext += f"{cmd}\n"
        configtext += "#\n"
        for cmd in scopelist:
            configtext += f"{cmd}\n"

        # Section - Internal Templates
        configtext += f"#\n#\n{'#'*55}\n#\n"
        configtext += templatetext

        # Section - Keystores, ID Arrays, and other settings
        configtext += "#\n#\n"
        for cmd in keylist:
            configtext += f"{cmd}\n"
        configtext += "#\n#\n"
        for cmd in idarraylist:
            configtext += f"{cmd}\n"
        configtext += "#\n#\n"
        for cmd in associationlist:
            configtext += f"{cmd}\n"
        configtext += "#\n#\n"
        configtext += f"{dkeystore}\n"
        configtext += f"{gkeystore}\n"
        configtext += f"{dtemplate}\n"
        configtext += f"{imagefile}\n"
        configtext += f"{imagesup}\n"
        configtext += f"{delaykey}\n"
        configtext += "#\n"
        for cmd in intglist:
            configtext += f"{cmd}\n"
        configtext += "#\n"
        for cmd in exkeystlist:
            configtext += f"{cmd}\n"
        configtext += "#\n"
        for cmd in extemplist:
            configtext += f"{cmd}\n"
        configtext += f"#\n#\n{'#'*55}"

        print(configtext)

    def show_config_dhcpd(self):
        """Config function"""
        return ["This feature not yet implemented."]

    def show_config_template(self):
        """Config function"""
        return ["This feature not yet implemented."]

    def show_config_keystore(self):
        """Config function"""
        return ["This feature not yet implemented."]

    def show_config_idarray(self):
        """Config function"""
        return ["This feature not yet implemented."]

    def show_config_association(self):
        """Config function"""
        return ["This feature not yet implemented."]

    def show_config_integration(self):
        """Config function"""
        intglist = []
        for iden in self.running["integrations"]:
            for key in self.running["integrations"][iden]:
                value = self.running["integrations"][iden][key]
                if not isinstance(value, str):
                    value = f"'{json.dumps(value)}'"
                else:
                    if " " in value:
                        value = f"'{value}'"
                intglist.append(f"ztp set integration {iden} {key} {value}")
            intglist.append("#")
        return intglist

    def show_config_section(self, secinput):
        """Config function"""
        for section in self.sections:
            if section["name"] == secinput:
                return section["function"]()
        print(f"Section ({secinput}) not found!")
        return ""

    def calcopt125hex(self):
        """Config function"""
        # Basedata meaning as follows:
        ### 00 00 00 09 = Cisco vendor specific code
        basedata = "000000090a05"
        filenamedata = self.running["imagediscoveryfile"].encode("utf-8").hex()
        lenval = f"{int(len(filenamedata)/2):x}"
        if len(lenval) < 2:
            lenval = "0"+lenval
        return basedata+lenval+filenamedata

    def ciscohex(self, hexdata):
        """Config function"""
        last = 0
        current = 1
        templist = []
        for _ in hexdata:
            if (len(hexdata) - last) < 4:
                templist.append(hexdata[last:len(hexdata)])
                break
            if current%4 == 0:
                templist.append(hexdata[last:current])
                last = current
            current += 1
        result = ""
        for quad in templist:
            result += quad + "."
        return result[:len(result)-1]

    def isc_hex(self, hexdata):
        """Config function"""
        return ":".join(map(''.join, zip(*[iter(hexdata)]*2))).upper()

    def opt125(self, mode):
        """Config function"""
        if mode == "windows":
            print(
                "    Follow the below Instructions:\n"
                "        - Open the Windows DHCP Server admin window\n"
                "        - Right click on the 'IPv4' object under the DHCP server name\n"
                "            - Select 'Set Predefined Options'\n"
                "        - Click the 'Add' button\n"
                "            - Set the following values\n"
                "                - Name        = Cisco Image Discovery File\n"
                "                - Data Type   = Encapsulated\n"
                "                - Code        = 125\n"
                "                - Description = Used by FreeZTP for IOS upgrade\n"
                "            - Click OK\n"
                "        - Click OK again\n\n"
                "        - Find the DHCP scope serving ZTP devices\n"
                "        - Expand the scope and right click 'Scope Options'\n"
                "            - Click 'Configure Options'\n"
                "        - Scroll down and check the box for option '125 Cisco Image Discovery File'\n"
                "        - Place the typing cursor into the data field under 'Binary'\n"
                "        - Copy and paste the below hex code into the firewalld\n"
                f"            - Hex code between quotes - '{self.calcopt125hex()}'\n"
                "        - You should see the ZTP configured imagediscoveryfile name under the 'ASCII' field\n"
                "        - Click OK\n"
                "        - Close the Windows DHCP Server admin window\n"
            )
            return None

        if mode == "cisco":
            _ = self.running["imagediscoveryfile"].encode("hex")
            print("\n\nAdd the below line to your 'ip dhcp pool XXXX' config:\n")
            info = self.ciscohex(self.calcopt125hex())
            print(f"option 125 hex {info}\n\n")
            return None

        if mode == "isc":
            return self.isc_hex(self.calcopt125hex())

        return None

    def hidden_list_ids(self):
        """Config function"""
        for iden in list(self.running["keyvalstore"]):
            print(iden)

    def hidden_list_keys(self, iden):
        """Config function"""
        try:
            for key in list(self.running["keyvalstore"][iden]):
                print(key)
        except KeyError:
            pass

    def hidden_list_arrays(self):
        """Config function"""
        for arrayname in list(self.running["idarrays"]):
            print(arrayname)

    def hidden_list_array_members(self):
        """Config function"""
        for arrayname in list(self.running["idarrays"]):
            for member in self.running["idarrays"][arrayname]:
                print(member)

    def hidden_list_array_name_options(self):
        """Config function"""
        done = []
        for arrayname in list(self.running["idarrays"]):
            done.append(arrayname)
            print(arrayname)
        for keystorename in list(self.running["keyvalstore"]):
            if keystorename not in done:
                print(keystorename)

    def hidden_list_snmpoid(self):
        """Config function"""
        for oid in self.running["snmpoid"]:
            print(oid)

    def hidden_list_templates(self):
        """Config function"""
        for template in self.running["templates"]:
            print(template)
        for template in self.running["external-templates"]:
            print(template)

    def hidden_list_external_templates(self):
        """Config function"""
        for template in self.running["external-templates"]:
            print(template)

    def hidden_list_associations(self):
        """Config function"""
        for association in self.running["associations"]:
            print(association)

    def hidden_list_all_ids(self):
        """Config function"""
        allids = {}  # Using a dict to automatically remove duplicates
        for iden in list(self.running["keyvalstore"]):
            allids.update({iden: None})
        for arrayname in list(self.running["idarrays"]):
            allids.update({arrayname: None})
        for association in self.running["associations"]:
            allids.update({association: None})
        for each in list(allids):
            print(each)

    def hidden_list_image_files(self):
        """Config function"""
        for each in os.listdir(self.running["tftproot"]):
            print(each)

    def hidden_list_dhcpd_options(self):
        """Config function"""
        for option in self.running["dhcpd-options"]:
            print(option)

    def hidden_list_dhcpd_option_types(self):
        """Config function"""
        for typ in self.dhcp_option_types:
            print(typ)

    def hidden_show_dhcpd_option(self, opt_name):
        """Config function"""
        print(self.running["dhcpd-options"][opt_name]["type"])

    def hidden_list_dhcpd_scopes(self):
        """Config function"""
        for scope in self.running["dhcpd"]:
            print(scope)

    def hidden_list_integrations(self):
        """Config function"""
        for scope in self.running["integrations"]:
            print(scope)

    def hidden_list_external_keystores(self):
        """Config function"""
        for scope in self.running["external-keystores"]:
            print(scope)

    def hidden_list_integration_types(self):
        """Config function"""
        for typ in integration_main.mods:
            print(typ)

    def hidden_list_external_keystore_types(self):
        """Config function"""
        for typ in external_keystore_main.mods:
            print(typ)

    def hidden_show_integration_keys(self, iden):
        """Config function"""
        try:
            for key in list(self.running["integrations"][iden]):
                print(key)
        except KeyError:
            pass

    def hidden_show_external_keystore_keys(self, iden):
        """Config function"""
        try:
            for key in list(self.running["external-keystores"][iden]):
                print(key)
        except KeyError:
            pass

    def hidden_show_integration_opts(self, iden):
        """Config function"""
        try:
            typ = self.running["integrations"][iden]["type"]
            options = integration_main.mods[typ].options
            for option in options:
                print(option)
        except KeyError:
            pass

    def hidden_show_external_keystore_opts(self, iden):
        """Config function"""
        try:
            typ = self.running["external-keystores"][iden]["type"]
            options = external_keystore_main.mods[typ].options
            for option in options:
                print(option)
        except KeyError:
            pass

    def dhcpd_compile(self):
        """Config function"""
        result = "########### FREEZTP DHCP SCOPES ###########\n"
        result += "############## DO NOT MODIFY ##############\n"
        result += "option imagediscoveryfile-option code 125 = string;\n"
        for option in self.running["dhcpd-options"]:
            typ = self.running["dhcpd-options"][option]["type"]
            code = self.running["dhcpd-options"][option]["code"]
            # result += "option {} code {} = {};\n".format(option, code, typ)
            result += f"option {option} code {code} = {typ};\n"
        result += "#\n"
        result += "#"
        mappings = {
        "gateway": " option routers <value>;",
        "dns-servers": " option domain-name-servers <value>;",
        "domain-name": ' option domain-name "<value>";',
        "lease-time": " max-lease-time <value>;"
        }
        for scope in self.running["dhcpd"]:
            ### Run Basic Checks
            if "subnet" not in self.running["dhcpd"][scope]:
                print(f"ERROR: DHCP Scope {scope} has no subnet defined. A subnet is required!. Compiling stopped.")
                sys.exit()

            elif "first-address" in self.running["dhcpd"][scope] and "last-address" not in self.running["dhcpd"][scope]:
                print(f"ERROR: Need to define a 'last-address' in scope {scope}. Compiling stopped.")
                sys.exit()

            elif "last-address" in self.running["dhcpd"][scope] and "first-address" not in self.running["dhcpd"][scope]:
                print(f"ERROR: Need to define a 'first-address' in scope {scope}. Compiling stopped.")
                sys.exit()

            else:
                ### Start Compiling
                scopetext = f"#### Scope: {scope} ####"
                ending = f" }}\n{'#'*len(scopetext)}"
                scopetext = f"\n#\n{scopetext}\n"

                subnet = netaddr.IPNetwork(self.running["dhcpd"][scope]["subnet"])
                net = str(subnet.network)
                mask = str(subnet.netmask)

                scopetext += f"subnet {net} netmask {mask} {{\n"

                for option in self.running["dhcpd"][scope]:
                    if option in mappings:
                        value = str(self.running["dhcpd"][scope][option])
                        txt = mappings[option].replace("<value>", value)
                        scopetext += f"{txt}\n"
                    elif option == "first-address":
                        first = self.running["dhcpd"][scope]["first-address"]
                        last = self.running["dhcpd"][scope]["last-address"]
                        txt = f" range {first} {last};"
                        scopetext += f"{txt}\n"
                    elif option in self.running["dhcpd-options"]:
                        txt = f' option {option} {self.running["dhcpd"][scope][option]};'
                        scopetext += f"{txt}\n"
                if self.running["dhcpd"][scope]["imagediscoveryfile-option"] == "enable":
                    opt125val = self.opt125("isc")
                    txt = f" send imagediscoveryfile-option {opt125val};"
                    scopetext += f"{txt}\n"

                scopetext += ending
                result += scopetext
        return result

    def dhcpd_commit(self):
        """Config function"""
        dhcpdata = self.dhcpd_compile()
        with open("/etc/dhcp/dhcpd.conf", "r", encoding="utf8") as f:
            filedatalist = f.readlines()
        index = 1
        for line in filedatalist:
            if line == '########### FREEZTP DHCP SCOPES ###########\n':
                break

            index += 1
        strippeddata = "".join(filedatalist[:index-1])
        strippeddata += dhcpdata
        print(f"\n{'#'*18} Writing the below to the DHCP config file {'#'*18}")
        print(f"{'-'*79}\n")
        print(strippeddata)
        print(f"\n{'-'*79}\n")

        try:
            with open("/etc/dhcp/dhcpd.conf", "w", encoding="utf8") as f:
                f.write(strippeddata)
        except PermissionError:
            print("CHANGE ABORTED: Error writing config. Try 'sudo'")
            sys.exit()
        print("\nWrite Complete. Restarting DHCP Service...\n")
        osd.service_control("restart", osd.DHCPSVC)
        osd.service_control("status", osd.DHCPSVC)

    def get_addresses(self):
        """Config function"""
        result = []
        for iface in netifaces.interfaces():
            addressdict = netifaces.ifaddresses(iface)
            for addid in addressdict:
                for d in addressdict[addid]:
                    if "addr" in d:
                        addr = d["addr"]
                    addr = d["addr"] if "addr" in d else "none"
                    netmask = d["netmask"] if "netmask" in d else "none"
                    result.append((iface, addr, netmask))
        return result

    def filter_ips(self, iplist):
        """Config function"""
        result = []
        for adtup in iplist:
            try:
                na_mask = netaddr.IPAddress(adtup[2].split("/")[0])
                bits = netaddr.IPAddress(na_mask).netmask_bits()
                ip_composed = f"{adtup[1].split("%")[0]}/{str(bits)}"
                na_net = netaddr.IPNetwork(ip_composed)
                uni = na_net.is_unicast()
                loc = na_net.is_link_local()
                loop = na_net.is_loopback()
                multi = na_net.is_multicast()
                res = na_net.is_reserved()
                host = na_mask.is_hostmask()

                if (uni, loc, loop, multi, res, host) == (True, False, False, False, False, False):
                    # Unicast address without /32 or /128 host mask
                    if ":" not in ip_composed:
                        # IPv4 unicast address
                        result.append((adtup[0], adtup[1], adtup[2], str(na_net.cidr)))
                    else:
                        # IPv6 unicast address (non-link local)
                        pass
            except netaddr.AddrFormatError:
                # HW address (MAC), loopback IPs, IPs with host mask, IPv6 link local
                pass

        return result

    def _write_interfaces(self, iflist):
        """Config function"""
        if os.path.isfile("/etc/default/isc-dhcp-server"):
            ifstr = " ".join(iflist)
            newfilelines = []
            with open("/etc/default/isc-dhcp-server", "r", encoding="utf8") as f:
                filedatalist = f.readlines()
            for line in filedatalist:
                if "INTERFACESv4=" in line:
                    newfilelines.append(f'INTERFACESv4="{ifstr}"')
                elif "INTERFACES=" in line:
                    newfilelines.append(f'INTERFACES="{ifstr}"')
                else:
                    newfilelines.append(line)
            newfile = "\n".join(newfilelines)
            with open("/etc/default/isc-dhcp-server", "w", encoding="utf8") as f:
                f.write(newfile)

    def auto_dhcpd(self):
        """Config function"""
        print(f"{'*'*10} IMPORTANT * IMPORTANT * IMPORTANT {'*'*10}")
        print("Autodetection can often detect an incorrect subnet mask.")
        print("You may need to correct the subnet on auto built scopes.")
        print("You must set the 'first-address' and 'last-address' settings")
        print("for any auto-built scope before it will serve IP addresses\n")
        print("You must commit changes with 'ztp request dhcpd-commit'\n")
        print(f"{'*'*55}\n\n")
        print("Detecting interfaces and determining usable IP addresses...")
        ips = self.filter_ips(self.get_addresses())
        iflist = []
        print(f"  Found: {ips}\nCreating Scopes...")
        for net in ips:
            scopename = f"INTERFACE-{net[0].upper()}"
            print(f"  Building Scope {scopename}")
            subnet = net[3]
            myip = net[1]
            cmd1 = f"ztp set dhcpd {scopename} subnet {subnet}"
            api1 = ['ztp', 'set', 'dhcpd', scopename, 'subnet', subnet]
            cmd2 = f"ztp set dhcpd {scopename} ztp-tftp-address {myip}"
            api2 = ['ztp', 'set', 'dhcpd', scopename, 'ztp-tftp-address', myip]
            print(f"    Injecting Command: {cmd1}")
            self.set_dhcpd(api1)
            print(f"    Injecting Command: {cmd2}")
            self.set_dhcpd(api2)
            iflist.append(net[0])
        self._write_interfaces(iflist)
        print("\nComplete!\n")


class log_management:
    """
    Log Management Class: Handles log show and clear actions
    """
    def __init__(self):
        self.logfile = LOG_FILE

    def show(self, args):
        """Log management function"""
        if len(args) == 3:
            subprocess.run(["more", self.logfile], capture_output=False, check=True)
        else:
            if args[3].lower() == "tail":
                if len(args) == 4:
                    self.tail()
                else:
                    try:
                        int(args[4])
                        self.tail(args[4])
                    except ValueError:
                        print(f"Invalid input '{args[4]}'. Must be an integer")
            else:
                print(f"Invalid input '{args[3]}'")

    def tail(self, length="25"):
        """Log management function"""
        print("\nUse CTRL + C to exit from the tail\n\n")
        try:
            subprocess.run(["tail", "-fn", length, self.logfile], capture_output=False, check=True)
        except KeyboardInterrupt:
            sys.exit()

    def clear(self):
        """Log management function"""
        try:
            with open(self.logfile,"w", encoding="utf8") as f:
                f.write("")
        except PermissionError:
            print("CHANGE ABORTED: Error writing config. Try 'sudo'")


class installer:
    """
    Installer class: A simple holder class which contains all of the
    installation scripts used to install/upgrade the ZTP server
    """
    defaultconfig = r'''{
    "associations": {
        "SERIAL100": "SHORT_TEMPLATE",
        "STACK1": "LONG_TEMPLATE"
    },
    "community": "secretcommunity",
    "default-keystore": "DEFAULT_VALUES",
    "default-template": "LONG_TEMPLATE",
    "delay-keystore": 1000,
    "dhcpd": {
    },
    "dhcpd-options": {
        "ztp-tftp-address": {
            "code": 150,
            "type": "ip-address"
        }
    },
    "external-keystores": {
    },
    "external-templates": {
    },
    "file-cache-timeout": 10,
    "global-keystore": null,
    "idarrays": {
        "STACK1": [
            "SERIAL1",
            "SERIAL2",
            "SERIAL3"
        ]
    },
    "image-supression": 3600,
    "imagediscoveryfile": "freeztp_ios_upgrade",
    "imagefile": "cat3k_caa-universalk9.SPA.03.06.06.E.152-2.E6.bin",
    "initialfilename": "network-confg",
    "integrations": {
    },
    "keyvalstore": {
        "DEFAULT_VALUES": {
            "hostname": "UNKNOWN_HOST",
            "vl1_ip_address": "dhcp"
        },
        "SERIAL100": {
            "hostname": "SOMEDEVICE",
            "vl1_ip_address": "10.0.0.201"
        },
        "STACK1": {
            "hostname": "CORESWITCH",
            "vl1_ip_address": "10.0.0.200",
            "vl1_netmask": "255.255.255.0"
        }
    },
    "logging": {
        "merged-config-to-custom-file": "disable",
        "merged-config-to-mainlog": "enable"
    },
    "snmpoid": {
        "C9K_CHASSIS_SERIAL": "1.3.6.1.2.1.47.1.1.1.1.11.1",
        "C9K_MOD1_SERIAL": "1.3.6.1.2.1.47.1.1.1.1.11.1000",
        "C9800_SERIAL": "1.3.6.1.2.1.47.1.1.1.1.11.2",
        "C3K_COMPACT_SERIAL": "1.3.6.1.2.1.47.1.1.1.1.11.1001"
    },
    "starttemplate": {
        "delineator": "^",
        "value": "hostname {{ autohostname }}\n!\nsnmp-server community {{ community }} RO\n!\nusername ztp privilege 15 secret ZtpPass123!\n!\naaa new-model\naaa authentication login default local\naaa authorization console\naaa authorization exec default local\n!\nno ip domain lookup\nno ip domain-lookup\n!\nline con 0\n logging synchronous\n transport preferred none\nline vty 0 15\n logging synchronous\n transport input all\n transport preferred none\nend"
    },
    "suffix": "-confg",
    "templates": {
        "LONG_TEMPLATE": {
            "delineator": "^",
            "value": "hostname {{ hostname }}\n!\ninterface Vlan1\n ip address {{ vl1_ip_address }} {{ vl1_netmask }}\n no shut\n!\n!{% for interface in range(1,4) %}\ninterface GigabitEthernet1/0/{{ interface }}\n description User Port (VLAN 1)\n switchport access vlan 1\n switchport mode access\n no shutdown\n!{% endfor %}\n!\nno ip domain lookup\nno ip domain-lookup\n!\nusername ztp privilege 15 secret ZtpPass123!\n!\naaa new-model\naaa authentication login default local\naaa authorization console\naaa authorization exec default local\n!\nline con 0\n logging synchronous\n transport preferred none\nline vty 0 15\n logging synchronous\n transport input all\n transport preferred none\nend"
        },
        "SHORT_TEMPLATE": {
            "delineator": "^",
            "value": "hostname {{ hostname }}\n!\ninterface Vlan1\n ip address {{ vl1_ip_address }} 255.255.255.0\n no shut\n!\nend"
        }
    },
    "tftproot": "/etc/ztp/tftproot/"
}'''

    def copy_binary(self):
        """Installer function"""
        binpath = "/bin/"
        binname = "ztp"
        print(f"\n{'#'*25}  Copying ZTP file to {binpath}{binname}... ####\n")
        try:
            subprocess.run(
                ["cp", "ztp.py", f"{binpath}{binname}"],
                capture_output=False, check=True
            )
            subprocess.run(
                ["chmod", "777", f"{binpath}{binname}"],
                capture_output=False, check=True
            )
        except subprocess.CalledProcessError:
            print("\n#### INSTALL ABORTED: Try 'sudo' ####\n")
            sys.exit()

    def create_configfile(self):
        """Installer function"""
        cfg_path = "/etc/ztp/"
        cfg_name = "ztp.cfg"
        print(f"\n{'#'*25}  Creating default config in {cfg_path}{cfg_name}... ####\n")

        cfg_dict = json.loads(self.defaultconfig)
        cfg_json = json.dumps(cfg_dict, indent=4, sort_keys=True)
        subprocess.run(
            ["mkdir", "-p", cfg_path],
            capture_output=False, check=True
        )
        subprocess.run(
            ["mkdir", "-p", f"{cfg_path}tftproot/"],
            capture_output=False, check=True
        )
        with open(f"{cfg_path}{cfg_name}", "w", encoding="utf8") as f:
            f.write(cfg_json)

    def install_tftpy(self):
        """Installer function"""
        print(f"\n{'#'*25}  Installing tftpy via PIP... ####\n")
        subprocess.run(
            [
                "pip", "install", "--break-system-packages",
                "--root-user-action=ignore", "tftpy"
            ],
            capture_output=False, check=True
        )

    def disable_firewall(self):
        """Installer function"""
        print(f"\n{'#'*25}  Disabling firewall (if present)... ####\n")
        try:
            subprocess.run(["systemctl", "stop", "firewalld"], capture_output=False, check=True)
        except subprocess.CalledProcessError:
            print("Firewalld not running on system")
            return
        subprocess.run(["systemctl", "disable", "firewalld"], capture_output=False, check=True)
        print("Firewalld stopped and disabled")

    def install_dependencies(self):
        """Installer function"""
        osd.install_pkg(osd.PIPPKG)
        osd.install_pkg("telnet")
        # apt installed python modules for modern "externally managed environments"
        if "pysnmp" in absent_modules:
            osd.install_pkg("python3-pysnmp")
        if "requests" in absent_modules:
            osd.install_pkg("python3-requests")
        if "requests_toolbelt" in absent_modules:
            osd.install_pkg("python3-requests-toolbelt")
        if "jinja2" in absent_modules:
            osd.install_pkg("python3-jinja2")
        if "netaddr" in absent_modules:
            osd.install_pkg("python3-netaddr")
        if "netifaces" in absent_modules:
            osd.install_pkg("python3-netifaces")
        if "isc_dhcp_leases" in absent_modules:
            osd.install_pkg("python3-isc-dhcp-leases")

        # Installer will fail when setting up DHCP. Force restart so that
        # newly installed modules are available.
        if any(x in absent_modules for x in ["netaddr", "netifaces"]):
            print("\n\n####\nJust installed modules that installer requires.")
            print("(This will get better)\n\nPlease restart install.\n####\n")
            sys.exit()

    def dhcp_setup(self):
        """Installer function"""
        print(f"\n{'#'*25}  Installing ISC DHCPD... ####\n")
        osd.install_pkg(osd.DHCPPKG)
        osd.service_control("enable", osd.DHCPSVC)
        print("\n#### Loading ZTP configuration... ####\n")
        global config
        config = config_manager()
        print(f"\n{'#'*25}  Performing DHCPD Auto-Setup... ####\n")
        time.sleep(2)
        config.auto_dhcpd()
        time.sleep(2)
        config.dhcpd_commit()
        print(f"\n{'#'*25}  DHCPD Auto-Setup Complete. ####\n")

    def create_service(self):
        """Installer function"""
        print(f"\n{'#'*25}  Enabling ZTP as a service... ####\n")
        installfile = '''[Unit]
Description=FreeZTP Service
After=network.target

[Service]
Type=simple
User=root
ExecStart=/bin/bash -c 'cd /bin; python3 ztp run'
Restart=on-abort


[Install]
WantedBy=multi-user.target'''

        installpath = '/etc/systemd/system/ztp.service'

        with open(installpath, "w", encoding="utf8") as f:
            f.write(installfile)

        osd.service_control("enable", "ztp")
        osd.service_control("start", "ztp")

        print(f"ZTP service installed at {installpath}")

    def install_completion(self):
        """Installer function"""
        print(f"\n{'#'*25}  Installing BASH CLI Completion... ####\n")
        ##### BASH SCRIPT DATA START #####
        bash_complete_script = """#!/bin/bash

#####     ZTP Server BASH Complete Script   #####
#####        Written by John W Kerns        #####
#####       http://blog.packetsar.com       #####
#####  https://github.com/PackeTsar/freeztp #####

_ztp_complete()
{
  local cur prev
  COMPREPLY=()
  cur=${COMP_WORDS[COMP_CWORD]}
  prev=${COMP_WORDS[COMP_CWORD-1]}
  prev2=${COMP_WORDS[COMP_CWORD-2]}
  if [ $COMP_CWORD -eq 1 ]; then
    COMPREPLY=( $(compgen -W "run install upgrade show set clear request service version" -- $cur) )
  elif [ $COMP_CWORD -eq 2 ]; then
    case "$prev" in
      show)
        COMPREPLY=( $(compgen -W "config run status version log downloads dhcpd provisioning" -- $cur) )
        ;;
      hidden)
        COMPREPLY=( $(compgen -W "reset-config show" -- $cur) )
        ;;
      "set")
        COMPREPLY=( $(compgen -W "suffix initialfilename community snmpoid initial-template tftproot imagediscoveryfile file-cache-timeout integration external-keystore template external-template keystore idarray association default-keystore global-keystore default-template imagefile image-supression delay-keystore dhcpd-option dhcpd logging" -- $cur) )
        ;;
      "clear")
        COMPREPLY=( $(compgen -W "keystore idarray snmpoid integration external-keystore template external-template association dhcpd-option dhcpd log downloads provisioning" -- $cur) )
        ;;
      "request")
        COMPREPLY=( $(compgen -W "merge-test initial-merge default-keystore-test snmp-test dhcp-option-125 dhcpd-commit auto-dhcpd ipc-console integration-setup integration-test external-keystore-test keystore-csv-export" -- $cur) )
        ;;
      "service")
        COMPREPLY=( $(compgen -W "start stop restart status freeztp dhcpd all" -- $cur) )
        ;;
      *)
        ;;
    esac
  elif [ $COMP_CWORD -eq 3 ]; then
    case "$prev" in
      show)
        if [ "$prev2" == "hidden" ]; then
          COMPREPLY=( $(compgen -W "keystores keys idarrays idarray idarray-nameoptions snmpoids templates external-templates associations all_ids imagefiles dhcpd-options dhcpd-option-types dhcpd-option dhcpd-scopes integrations integration-types integration-opts integration-keys external-keystores external-keystore-types external-keystore-opts external-keystore-keys" -- $cur) )
        fi
        ;;
      freeztp)
        if [ "$prev2" == "service" ]; then
          COMPREPLY=( $(compgen -W "start stop restart" -- $cur) )
        fi
        ;;
      all)
        if [ "$prev2" == "service" ]; then
          COMPREPLY=( $(compgen -W "start stop restart" -- $cur) )
        fi
        ;;
      config)
        if [ "$prev2" == "show" ]; then
          COMPREPLY=( $(compgen -W "raw -" -- $cur) )
        fi
        ;;
      run)
        if [ "$prev2" == "show" ]; then
          COMPREPLY=( $(compgen -W "raw -" -- $cur) )
        fi
        ;;
      suffix)
        if [ "$prev2" == "set" ]; then
          COMPREPLY=( $(compgen -W "<value> -" -- $cur) )
        fi
        ;;
      log)
        if [ "$prev2" == "show" ]; then
          COMPREPLY=( $(compgen -W "tail -" -- $cur) )
        fi
        ;;
      downloads)
        if [ "$prev2" == "show" ]; then
          COMPREPLY=( $(compgen -W "live -" -- $cur) )
        fi
        ;;
      initialfilename)
        if [ "$prev2" == "set" ]; then
          COMPREPLY=( $(compgen -W "<value> -" -- $cur) )
        fi
        ;;
      file-cache-timeout)
        if [ "$prev2" == "set" ]; then
          COMPREPLY=( $(compgen -W "<timeout_in_seconds> -" -- $cur) )
        fi
        ;;
      snmpoid)
        local oids=$(for k in `ztp hidden show snmpoids`; do echo $k ; done)
        if [ "$prev2" == "set" ]; then
          COMPREPLY=( $(compgen -W "${oids} <name> -" -- $cur) )
        fi
        if [ "$prev2" == "clear" ]; then
          COMPREPLY=( $(compgen -W "${oids}" -- $cur) )
        fi
        ;;
      community)
        if [ "$prev2" == "set" ]; then
          COMPREPLY=( $(compgen -W "<value> -" -- $cur) )
        fi
        ;;
      snmpoid)
        if [ "$prev2" == "set" ]; then
          COMPREPLY=( $(compgen -W "<value> -" -- $cur) )
        fi
        ;;
      initial-template)
        if [ "$prev2" == "set" ]; then
          COMPREPLY=( $(compgen -W "<deliniation_character> -" -- $cur) )
        fi
        ;;
      tftproot)
        if [ "$prev2" == "set" ]; then
          COMPREPLY=( $(compgen -W "<tftp_root_directory> -" -- $cur) )
        fi
        ;;
      imagediscoveryfile)
        if [ "$prev2" == "set" ]; then
          COMPREPLY=( $(compgen -W "<filename> -" -- $cur) )
        fi
        ;;
      integration)
        local integrations=$(for k in `ztp hidden show integrations`; do echo $k ; done)
        if [ "$prev2" == "set" ]; then
          COMPREPLY=( $(compgen -W "${integrations} <svc_name> -" -- $cur) )
        fi
        if [ "$prev2" == "clear" ]; then
          COMPREPLY=( $(compgen -W "${integrations}" -- $cur) )
        fi
        ;;
      external-keystore)
        local exkeystores=$(for k in `ztp hidden show external-keystores`; do echo $k ; done)
        if [ "$prev2" == "set" ]; then
          COMPREPLY=( $(compgen -W "${exkeystores} <store_name> -" -- $cur) )
        fi
        if [ "$prev2" == "clear" ]; then
          COMPREPLY=( $(compgen -W "${exkeystores}" -- $cur) )
        fi
        ;;
      template)
        local templates=$(for k in `ztp hidden show templates`; do echo $k ; done)
        if [ "$prev2" == "set" ]; then
          COMPREPLY=( $(compgen -W "${templates} <template_name> -" -- $cur) )
        fi
        if [ "$prev2" == "clear" ]; then
          COMPREPLY=( $(compgen -W "${templates}" -- $cur) )
        fi
        ;;
      external-template)
        local templates=$(for k in `ztp hidden show external-templates`; do echo $k ; done)
        if [ "$prev2" == "set" ]; then
          COMPREPLY=( $(compgen -W "${templates} <template_name> -" -- $cur) )
        fi
        if [ "$prev2" == "clear" ]; then
          COMPREPLY=( $(compgen -W "${templates}" -- $cur) )
        fi
        ;;
      keystore)
        local ids=$(for id in `ztp hidden show keystores`; do echo $id ; done)
        if [ "$prev2" == "set" ]; then
          COMPREPLY=( $(compgen -W "${ids} <new_id_or_arrayname> -" -- $cur) )
        fi
        if [ "$prev2" == "clear" ]; then
          COMPREPLY=( $(compgen -W "${ids}" -- $cur) )
        fi
        ;;
      idarray)
        if [ "$prev2" == "set" ]; then
          local options=$(for id in `ztp hidden show idarray-nameoptions`; do echo $id ; done)
          COMPREPLY=( $(compgen -W "${options} <new_array_name> -" -- $cur) )
        fi
        if [ "$prev2" == "clear" ]; then
          local arrays=$(for id in `ztp hidden show idarrays`; do echo $id ; done)
          COMPREPLY=( $(compgen -W "${arrays}" -- $cur) )
        fi
        ;;
      association)
        if [ "$prev2" == "set" ]; then
          COMPREPLY=( $(compgen -W "id" -- $cur) )
        fi
        if [ "$prev2" == "clear" ]; then
          local asso=$(for id in `ztp hidden show associations`; do echo $id ; done)
          COMPREPLY=( $(compgen -W "${asso}" -- $cur) )
        fi
        ;;
      default-keystore)
        if [ "$prev2" == "set" ]; then
          local ids=$(for id in `ztp hidden show keystores`; do echo $id ; done)
          COMPREPLY=( $(compgen -W "${ids} <keystore-id> None" -- $cur) )
        fi
        ;;
      global-keystore)
        if [ "$prev2" == "set" ]; then
          local ids=$(for id in `ztp hidden show keystores`; do echo $id ; done)
          COMPREPLY=( $(compgen -W "${ids} <keystore-id> None" -- $cur) )
        fi
        ;;
      default-template)
        if [ "$prev2" == "set" ]; then
          local templates=$(for k in `ztp hidden show templates`; do echo $k ; done)
          COMPREPLY=( $(compgen -W "${templates} <template_name> None" -- $cur) )
        fi
        ;;
      imagefile)
        if [ "$prev2" == "set" ]; then
          local ids=$(for id in `ztp hidden show imagefiles`; do echo $id ; done)
          COMPREPLY=( $(compgen -W "${ids} <binary_image_file_name> -" -- $cur) )
        fi
        ;;
      image-supression)
        if [ "$prev2" == "set" ]; then
          COMPREPLY=( $(compgen -W "<seconds-to-supress> -" -- $cur) )
        fi
        ;;
      delay-keystore)
        if [ "$prev2" == "set" ]; then
          COMPREPLY=( $(compgen -W "<msec-to-delay> -" -- $cur) )
        fi
        ;;
      dhcpd-option)
        if [ "$prev2" == "set" ]; then
          local ids=$(for id in `ztp hidden show dhcpd-options`; do echo $id ; done)
          COMPREPLY=( $(compgen -W "${ids} <opt-name> -" -- $cur) )
        fi
        if [ "$prev2" == "clear" ]; then
          local ids=$(for id in `ztp hidden show dhcpd-options`; do echo $id ; done)
          COMPREPLY=( $(compgen -W "${ids}" -- $cur) )
        fi
        ;;
      dhcpd)
        if [ "$prev2" == "show" ]; then
          COMPREPLY=( $(compgen -W "leases" -- $cur) )
        fi
        if [ "$prev2" == "service" ]; then
          COMPREPLY=( $(compgen -W "start stop restart" -- $cur) )
        fi
        if [ "$prev2" == "set" ]; then
          local ids=$(for id in `ztp hidden show dhcpd-scopes`; do echo $id ; done)
          COMPREPLY=( $(compgen -W "${ids} <new_dhcp_scope_name> -" -- $cur) )
        fi
        if [ "$prev2" == "clear" ]; then
          local ids=$(for id in `ztp hidden show dhcpd-scopes`; do echo $id ; done)
          COMPREPLY=( $(compgen -W "${ids}" -- $cur) )
        fi
        ;;
      logging)
        if [ "$prev2" == "set" ]; then
          COMPREPLY=( $(compgen -W "merged-config-to-mainlog merged-config-to-custom-file" -- $cur) )
        fi
        ;;
      merge-test)
        local ids=$(for id in `ztp hidden show keystores`; do echo $id ; done)
        local mems=$(for id in `ztp hidden show idarray members`; do echo $id ; done)
        if [ "$prev2" == "request" ]; then
          COMPREPLY=( $(compgen -W "${ids} ${mems}" -- $cur) )
        fi
        ;;
      snmp-test)
        if [ "$prev2" == "request" ]; then
          COMPREPLY=( $(compgen -W "<ip-address> -" -- $cur) )
        fi
        ;;
      dhcp-option-125)
        if [ "$prev2" == "request" ]; then
          COMPREPLY=( $(compgen -W "cisco windows" -- $cur) )
        fi
        ;;
      integration-setup)
        if [ "$prev2" == "request" ]; then
          local objs=$(for id in `ztp hidden show integrations`; do echo $id ; done)
          COMPREPLY=( $(compgen -W "${objs} <svc_name> -" -- $cur) )
        fi
        ;;
      integration-test)
        if [ "$prev2" == "request" ]; then
          local objs=$(for id in `ztp hidden show integrations`; do echo $id ; done)
          COMPREPLY=( $(compgen -W "${objs} <svc_name> -" -- $cur) )
        fi
        ;;
      external-keystore-test)
        if [ "$prev2" == "request" ]; then
          local objs=$(for id in `ztp hidden show external-keystores`; do echo $id ; done)
          COMPREPLY=( $(compgen -W "${objs} <store_name> -" -- $cur) )
        fi
        ;;
      keystore-csv-export)
        if [ "$prev2" == "request" ]; then
          COMPREPLY=( $(compgen -W "<file_name> -" -- $cur) )
        fi
        ;;
      *)
        ;;
    esac
  elif [ $COMP_CWORD -eq 4 ]; then
    prev3=${COMP_WORDS[COMP_CWORD-3]}
    if [ "$prev2" == "keystore" ]; then
      local idkeys=$(for k in `ztp hidden show keys $prev`; do echo $k ; done)
      if [ "$prev3" == "set" ]; then
        COMPREPLY=( $(compgen -W "${idkeys} <new_key> -" -- $cur) )
      fi
      if [ "$prev3" == "clear" ]; then
        COMPREPLY=( $(compgen -W "${idkeys} all" -- $cur) )
      fi
    fi
    if [ "$prev2" == "show" ]; then
      if [ "$prev3" == "hidden" ]; then
        if [ "$prev" == "idarray" ]; then
          COMPREPLY=( $(compgen -W "members" -- $cur) )
        fi
        if [ "$prev" == "keys" ]; then
          local keystores=$(for k in `ztp hidden show keystores`; do echo $k ; done)
          COMPREPLY=( $(compgen -W "${keystores} <keystore> -" -- $cur) )
        fi
        if [ "$prev" == "integration-opts" ]; then
          local integrations=$(for k in `ztp hidden show integrations`; do echo $k ; done)
          COMPREPLY=( $(compgen -W "${integrations} <svc_name> -" -- $cur) )
        fi
        if [ "$prev" == "integration-keys" ]; then
          local integrations=$(for k in `ztp hidden show integrations`; do echo $k ; done)
          COMPREPLY=( $(compgen -W "${integrations} <svc_name> -" -- $cur) )
        fi
        if [ "$prev" == "dhcpd-option" ]; then
          local options=$(for k in `ztp hidden show dhcpd-options`; do echo $k ; done)
          COMPREPLY=( $(compgen -W "${options} -" -- $cur) )
        fi
      fi
    fi
    if [ "$prev2" == "integration" ]; then
      local keys=$(for k in `ztp hidden show integration-keys $prev`; do echo $k ; done)
      if [ "$prev3" == "set" ]; then
        local opts=$(for k in `ztp hidden show integration-opts $prev`; do echo $k ; done)
        COMPREPLY=( $(compgen -W "${opts} ${keys} type" -- $cur) )
      fi
      if [ "$prev3" == "clear" ]; then
        COMPREPLY=( $(compgen -W "${keys} all -" -- $cur) )
      fi
    fi
    if [ "$prev2" == "external-keystore" ]; then
      local keys=$(for k in `ztp hidden show external-keystore-keys $prev`; do echo $k ; done)
      if [ "$prev3" == "set" ]; then
        local opts=$(for k in `ztp hidden show external-keystore-opts $prev`; do echo $k ; done)
        COMPREPLY=( $(compgen -W "${opts} ${keys} type" -- $cur) )
      fi
      if [ "$prev3" == "clear" ]; then
        COMPREPLY=( $(compgen -W "${keys} all -" -- $cur) )
      fi
    fi
    if [ "$prev2" == "idarray" ]; then
      if [ "$prev3" == "set" ]; then
        COMPREPLY=( $(compgen -W "<real_id> -" -- $cur) )
      fi
    fi
    if [ "$prev2" == "log" ]; then
      if [ "$prev3" == "show" ]; then
        COMPREPLY=( $(compgen -W "<num_of_lines> -" -- $cur) )
      fi
    fi
    if [ "$prev2" == "snmpoid" ]; then
      if [ "$prev3" == "set" ]; then
        COMPREPLY=( $(compgen -W "<value> -" -- $cur) )
      fi
    fi
    if [ "$prev2" == "template" ]; then
      if [ "$prev3" == "set" ]; then
        COMPREPLY=( $(compgen -W "<end_char> -" -- $cur) )
      fi
    fi
    if [ "$prev2" == "external-template" ]; then
      if [ "$prev3" == "set" ]; then
        COMPREPLY=( $(compgen -W "file" -- $cur) )
      fi
    fi
    if [ "$prev2" == "association" ]; then
      if [ "$prev3" == "set" ]; then
        local allids=$(for k in `ztp hidden show all_ids`; do echo $k ; done)
        COMPREPLY=( $(compgen -W "<id/arrayname> ${allids} -" -- $cur) )
      fi
    fi
    if [ "$prev2" == "dhcpd-option" ]; then
      if [ "$prev3" == "set" ]; then
        COMPREPLY=( $(compgen -W "code" -- $cur) )
      fi
    fi
    if [ "$prev2" == "dhcpd" ]; then
      if [ "$prev3" == "set" ]; then
        local options=$(for k in `ztp hidden show dhcpd-options`; do echo $k ; done)
        COMPREPLY=( $(compgen -W "${options} subnet first-address last-address gateway dns-servers domain-name lease-time imagediscoveryfile-option" -- $cur) )
      fi
      if [ "$prev3" == "show" ]; then
        COMPREPLY=( $(compgen -W "current all raw" -- $cur) )
      fi
    fi
    if [ "$prev2" == "logging" ]; then
      if [ "$prev3" == "set" ]; then
        if [ "$prev" == "merged-config-to-mainlog" ]; then
          COMPREPLY=( $(compgen -W "enable disable" -- $cur) )
        fi
        if [ "$prev" == "merged-config-to-custom-file" ]; then
          COMPREPLY=( $(compgen -W "<filepath> disable" -- $cur) )
        fi
      fi
    fi
  elif [ $COMP_CWORD -eq 5 ]; then
    prev3=${COMP_WORDS[COMP_CWORD-3]}
    prev4=${COMP_WORDS[COMP_CWORD-4]}
    if [ "$prev4" == "set" ]; then
      if [ "$prev3" == "keystore" ]; then
        COMPREPLY=( $(compgen -W "<value> -" -- $cur) )
      fi
      if [ "$prev3" == "dhcpd-option" ]; then
        COMPREPLY=( $(compgen -W "<1-254> -" -- $cur) )
      fi
    fi
    if [ "$prev4" == "set" ]; then
      if [ "$prev3" == "integration" ]; then
        if [ "$prev" == "type" ]; then
          local types=$(for k in `ztp hidden show integration-types`; do echo $k ; done)
          COMPREPLY=( $(compgen -W "${types}" -- $cur) )
        else
          COMPREPLY=( $(compgen -W "<value> -" -- $cur) )
        fi
      fi
    fi
    if [ "$prev4" == "set" ]; then
      if [ "$prev3" == "external-keystore" ]; then
        if [ "$prev" == "type" ]; then
          local types=$(for k in `ztp hidden show external-keystore-types`; do echo $k ; done)
          COMPREPLY=( $(compgen -W "${types}" -- $cur) )
        else
          COMPREPLY=( $(compgen -W "<value> -" -- $cur) )
        fi
      fi
    fi
    if [ "$prev4" == "set" ]; then
      if [ "$prev3" == "association" ]; then
        COMPREPLY=( $(compgen -W "template" -- $cur) )
      fi
    fi
    if [ "$prev4" == "set" ]; then
      if [ "$prev3" == "external-template" ]; then
        COMPREPLY=( $(compgen -W "<filepath> -" -- $cur) )
      fi
    fi
    if [ "$prev4" == "set" ]; then
      if [ "$prev3" == "dhcpd" ]; then
        if [ "$prev" == "subnet" ]; then
          COMPREPLY=( $(compgen -W "<ipv4_subnet_value> -" -- $cur) )
        elif [ "$prev" == "first-address" ]; then
          COMPREPLY=( $(compgen -W "<first_address_to_lease> -" -- $cur) )
        elif [ "$prev" == "last-address" ]; then
          COMPREPLY=( $(compgen -W "<last_address_to_lease> -" -- $cur) )
        elif [ "$prev" == "gateway" ]; then
          COMPREPLY=( $(compgen -W "<gateway_ipv4_address> -" -- $cur) )
        elif [ "$prev" == "dns-servers" ]; then
          COMPREPLY=( $(compgen -W "<first_dns_ipv4_address> 8.8.8.8" -- $cur) )
        elif [ "$prev" == "domain-name" ]; then
          COMPREPLY=( $(compgen -W "<dns_search_domain> -" -- $cur) )
        elif [ "$prev" == "lease-time" ]; then
          COMPREPLY=( $(compgen -W "<lease_time_in_seconds> -" -- $cur) )
        elif [ "$prev" == "imagediscoveryfile-option" ]; then
          COMPREPLY=( $(compgen -W "enable disable" -- $cur) )
        else
          local typ=$(for k in `ztp hidden show dhcpd-option $prev`; do echo $k ; done)
          COMPREPLY=( $(compgen -W "<${typ}> -" -- $cur) )
        fi
      fi
    fi
  elif [ $COMP_CWORD -eq 6 ]; then
    prev4=${COMP_WORDS[COMP_CWORD-4]}
    prev5=${COMP_WORDS[COMP_CWORD-5]}
    if [ "$prev5" == "set" ]; then
      if [ "$prev4" == "association" ]; then
        local templates=$(for k in `ztp hidden show templates`; do echo $k ; done)
        COMPREPLY=( $(compgen -W "<template_name> ${templates} -" -- $cur) )
      fi
      if [ "$prev4" == "dhcpd-option" ]; then
        COMPREPLY=( $(compgen -W "type" -- $cur) )
      fi
    fi
  elif [ $COMP_CWORD -eq 7 ]; then
    prev5=${COMP_WORDS[COMP_CWORD-5]}
    prev6=${COMP_WORDS[COMP_CWORD-6]}
    if [ "$prev6" == "set" ]; then
      if [ "$prev5" == "dhcpd-option" ]; then
        local typs=$(for k in `ztp hidden show dhcpd-option-types`; do echo $k ; done)
        COMPREPLY=( $(compgen -W "${typs}" -- $cur) )
      fi
    fi
  fi
  return 0
} &&
complete -F _ztp_complete ztp &&
bind 'set show-all-if-ambiguous on'"""
        ##### BASH SCRIPT DATA STOP #####

        ##### Remove legacy script file #####
        if os.path.isfile('/etc/profile.d/ztp-complete.sh'):
            print("Legacy completion file detected at /etc/profile.d/ztp-complete.sh... Removing...")
            os.remove('/etc/profile.d/ztp-complete.sh')
            print("    Removed!")

        ##### Place script file #####
        installpath = '/etc/bash_completion.d/ztp_completion'
        with open(installpath, "w", encoding="utf8") as f:
            f.write(bash_complete_script)
        subprocess.run(["chmod", "777", "/etc/bash_completion.d/ztp_completion"], capture_output=False, check=True)
        print("Auto-complete script installed to /etc/bash_completion.d/ztp_completion")

        ##### Run script file from profile #####
        rcfilepath = os.path.join(os.path.expanduser("~") , ".bashrc")
        with open(rcfilepath, "r", encoding="utf8") as f:
            rcfile = f.read()
        if "source /etc/bash_completion.d/ztp_completion" not in rcfile:
            print(f"Adding completion file to user profile in {rcfilepath}")
            with open(rcfilepath, "a", encoding="utf8") as f:
                f.write("\n\n\n# FreeZTP BASH Completion\nsource /etc/bash_completion.d/ztp_completion")

def make_table(columnorder, tabledata):
    """Create a table for on screen display"""
    ##### Check and fix input type #####
    if not isinstance(tabledata, list):
        tabledata = [tabledata] # Nest it in a list

    ##### Set seperators and spacers #####
    tablewrap = "#" # The character used to wrap the table
    headsep = "=" # The character used to seperate the headers from the table values
    columnsep = "|" # The character used to seperate each value in the table
    columnspace = "  " # The amount of space between the largest value and its column seperator

    ##### Create head keyed dict with int value of longest head or item
    len_dict = {}
    # Create initial values with lengths of headers
    for columnhead in columnorder:
        len_dict[columnhead] = len(columnhead)

    # Update values as longer items are found
    for row in tabledata:
        for item in columnorder:
            if len(str(row[item])) > len_dict[item]:
                len_dict[item] = len(str(row[item]))

    ##### Calculate total table width #####
    totalwidth = sum(
        [
            sum(len_dict.values()), # sum of max col widths
            len(columnorder) * len(columnspace) * 2, # len of field spacing
            len(columnorder) - 1, # len of all separators
            2 # len of leading / trailing characters
        ]
    )

    # Top line
    result = f"{tablewrap*totalwidth}\n{tablewrap}"

    ##### Build Header #####
    column_remaining = len(columnorder)
    for columnhead in columnorder:
        # Cell size with spacers
        l_cell = len_dict[columnhead] + (2 * len(columnspace))
        # Length of data in cell
        l_data = len(columnhead)
        result += "".join(
            [
                # Lead space is half of cell length minus data length
                " " * int((l_cell - l_data) / 2),
                columnhead,
                # Tail space is cell length minus consumed space
                " " * (l_cell - l_data - int((l_cell - l_data) / 2))
            ]
        )

        if column_remaining > 1:
            result += columnsep

        column_remaining -= 1

    # Header / Data separator
    result += f"{tablewrap}\n{tablewrap}{headsep*(totalwidth-2)}{tablewrap}\n"

    ##### Build table contents #####
    result += tablewrap
    for row in tabledata:
        column_remaining = len(columnorder)
        for columnhead in columnorder:
            # Cell size with spacers
            l_cell = len_dict[columnhead] + (2 * len(columnspace))
            # Length of data in cell
            l_data = len(str(row[columnhead]))
            # Regex from 1.5.1. Not sure if it is needed. Disabled for now.
            # l_data = len(re.sub(r'\x1b[^m]*m', "",  str(row[columnhead])))
            result += "".join(
                [
                    # Lead space is half of cell length minus data length
                    " " * int((l_cell - l_data) / 2),
                    str(row[columnhead]),
                    # Tail space is cell length minus consumed space
                    " " * (l_cell - l_data - int((l_cell - l_data) / 2))
                ]
            )

            if column_remaining == 1:
                result += tablewrap + "\n" + tablewrap
            else:
                result += columnsep

            column_remaining -= 1

    result += tablewrap * (totalwidth - 1)

    return result


class tracking_class:
    """Track downloads and provisioning"""
    def __init__(self, client=False):
        self._master = {}
        self.store = persistent_store("tracking")
        self.provdb = persistent_store("provisioning")
        self.files = []
        if not client:
            self.status = self.store.recall()
            self.mthread = threading.Thread(target=self._maintenance)
            self.mthread.daemon = True
            self.mthread.start()
            self.ipc_server()

    def find_session(self, args):
        """Tracking function"""
        for session, data in self._master.items():
            if args["filename"]:
                if args["filename"] == data.filename:
                    if data.active:
                        return session
            else:
                if args["port"] in data.ports:
                    if data.active:
                        return session
        return False

    def report(self, args):
        """Tracking function"""
        session = self.find_session(args)
        if session:
            self._master[session].update(args)  # Send update to session
        if not session:
            if args["source"] != "end":
                filename = args["filename"]
                ip = args["ipaddr"]
                log.info("New transfer of (%s) from (%s) detected", filename, ip)
                self._master.update({str(time.time()): self.request_class(args, self)})

    def _maintenance(self):
        thread = threading.Thread(target=self._maintain_store)
        thread.daemon = True
        thread.start()
        while True:
            time.sleep(1)
            if not thread.is_alive():
                log.warning("Maintenance thread died. Restarting")
                thread = threading.Thread(target=self._maintain_store)
                thread.daemon = True
                thread.start()

    def _maintain_store(self):
        while True:
            time.sleep(10)
            ### Update all downloads in memory (self._master)
            for session, vals in self._master.items():
                vals.update_percent()
                vals.update_rate()
                data = {
                    "time": vals.friendlytime,
                    "ipaddr": vals.ipaddr,
                    "ports": vals.ports,
                    "filename": vals.filename,
                    "position": vals.position,
                    "bytessent": vals.position,
                    "active": vals.active,
                    "filesize": vals.filesize,
                    "percent": vals.percent,
                    "rate": vals.rate
                }
                self.status.update({session: data})
            ### Mark any old downloads in store (and not in mem) as dead
            for session in self.status:
                if session not in self._master:
                    self.status[session]["active"] = False
            self.store(self.status)

    class request_class:
        """Tracking function"""
        def __init__(self, args, parent):
            self.ipaddr = None
            self.ports = {}
            self.filename = None
            self.position = 0
            self.last_position = 0
            self.parent = parent
            self.active = True
            self.threads = []
            self.filesize = None
            self.file = None
            self.percent = None
            self.rate = 0
            self.creation = time.time()
            self.friendlytime = time.strftime("%Y-%m-%d %H:%M:%S")
            self.lastupdate = self.creation
            self._inactivity_timeout(30)
            self.update(args)

        def update(self, args): # Update this object from a report
            """Tracking function"""
            self.lastupdate = time.time()
            if args["port"]:
                if args["port"] not in self.ports:
                    self.ports.update({args["port"]: time.time()})
            for arg in args:  # For each passed attrib
                if args[arg]:  # If it has a value
                    if arg == "ipaddr":
                        self.ipaddr = args[arg]
                    elif arg == "filename":
                        if not self.filesize:
                            self.filename = args[arg]
                            self.check_file()
                    elif arg == "position":
                        self.position = args[arg]
                    elif arg == "filesize":
                        self.filesize = args[arg]
                    elif arg == "file":
                        self.file = args[arg]

        def _inactivity_timeout(self, seconds, thread=False):
            if not thread:  #If not started in a thread, restart in a thread
                thread = threading.Thread(target=self._inactivity_timeout,
                    args=(seconds, True))
                thread.daemon = True
                thread.start()
                self.threads.append(thread)  # Add to list of session threads
                return None

            while True:
                if not self.active:  # If this session is no longer inactive
                    return None  # Return and stop the thread

                if time.time() - self.lastupdate > seconds:
                    # If there has been no activity
                    # in the timeout period
                    self.active = False  # Mark session as inactive
                time.sleep(0.1)  # Sleep for .1 seconds

        def check_file(self):
            """Tracking function"""
            path = config.running["tftproot"]+self.filename
            if os.path.isfile(path):
                self.filesize = os.path.getsize(path)

        def update_percent(self):
            """Tracking function"""
            if self.filesize:
                percent = round(100.0*self.position/self.filesize, 4)
                if percent > 100:
                    self.percent = 100.00
                else:
                    self.percent = percent

        def update_rate(self):
            """Tracking function"""
            diff = self.position - self.last_position
            rate = diff * 8
            if rate > 1000000:
                self.rate = str(rate/1000000.0) + " Mbps"
            elif rate > 1000:
                self.rate = str(rate/1000.0) + " Kbps"
            else:
                self.rate = str(rate) + " bps"
            self.last_position = self.position

    class dhcplease_class:
        """Tracking function"""
        def __init__(self):
            self.leasesobj = isc.IscDhcpLeases(osd.DHCPLEASES)

        def utc_to_local(self, dt):
            """Tracking function"""
            if time.localtime().tm_isdst:
                return dt - datetime.timedelta(seconds = time.altzone)

            return dt - datetime.timedelta(seconds = time.timezone)

        def get(self, mode="current"):
            """Tracking function"""
            index = 0
            result = {}
            if mode == "current":
                leases = self.leasesobj.get_current()
                for lease in leases.values():
                    result.update({index: self._format_lease(lease)})
                    index += 1
                return result

            leases = self.leasesobj.get()
            for lease in leases:
                result.update({index: self._format_lease(lease)})
                index += 1
            return result

        def _format_lease(self, lease):
            try:
                uid = lease.data["uid"]
            except KeyError:
                uid = None
            result = {
                "ip": lease.ip,
                "ethernet": lease.ethernet,
                "hostname": lease.hostname,
                "state": lease.binding_state,
                "start": self.utc_to_local(lease.start).strftime("%Y-%m-%d %H:%M:%S"),
                "end": self.utc_to_local(lease.end).strftime("%Y-%m-%d %H:%M:%S"),
                "uid": uid
            }
            return result

    def show_downloads(self, _):
        """Tracking function"""
        data = []
        d = self.store.recall()
        dlist = list(d)
        dlist.sort(reverse=True)
        for dload in dlist:
            data.append(d[dload])

        return make_table(['time', 'ipaddr', 'filename', 'filesize', 'bytessent', 'percent', 'rate', 'active'], data)

    class screen:
        """Tracking function"""
        def __init__(self):
            self.win = curses.initscr()
            curses.noecho()
            curses.cbreak()

        def write(self, data):
            """Tracking function"""
            linelist = data.split("\n")
            index = 0
            #self.win.clear()
            for line in linelist:
                self.win.addstr(index, 0, line)
                index += 1
            self.win.refresh()

    def clear_downloads(self, nested=False):
        """Tracking function"""
        if nested:
            self._master = {}
            self.status = {}
            self.store({})
        else:
            try:
                client = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
                client.connect(('localhost', 10000))
                print("Service Running. Clearing downloads with IPC")
                time.sleep(0.1)
                client.send("clear downloads\n".encode("utf-8"))
                time.sleep(0.1)
                client.send("exit\n".encode("utf-8"))
                time.sleep(0.1)
                client.close()
            except socket.error:
                print("Service not running. Clearing store.")
                try:
                    self.store({})
                except PermissionError:
                    print("TASK ABORTED: Error writing PDB. Try 'sudo'")

    def ipc_server(self):
        """Tracking function"""
        self.ipcthread = threading.Thread(target=self._status_ipc)
        self.ipcthread.daemon = True
        self.ipcthread.start()

    def _status_ipc(self):
        while True:
            # v6 family (PSC - Why? Could be internal.)
            sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("", 10000))
            sock.listen(1024)
            client, addr = sock.accept()
            thread = threading.Thread(target=self._status_ipc_talker, args=(client,addr))
            thread.start() # Start talker thread to listen to port

    def _status_ipc_talker(self, client, addr):
        interactive = False
        table = (
            "- threads\n"
            "- clear downloads\n"
            "- clear provisioning\n"
            "- get downloads\n"
            "- exit\n\n"
        )
        log.info("IPC Connection opened from %s", addr)
        while True:
            if interactive:
                client.send("\nZTP# ".encode("utf-8"))

            try:
                recv = client.recv(1024)
            except ConnectionResetError:
                log.info("IPC client disconnected.")
                return
            recieve = recv.decode("utf-8")

            if len(recieve) > 0:
                if "?" in recieve:
                    client.send(table.encode("utf-8"))
                elif "exit" in recieve:
                    log.info("IPC Connection closed by %s", addr)
                    client.close()
                    return
                elif "threads" in recieve:
                    msg = f"Thread count: {threading.active_count()}\n"
                    for t in threading.enumerate():
                        msg += (
                            f"Name: {t.name} | ID: {t.ident} | Daemon: "
                            "{t.daemon}\n"
                        )
                    client.send(f"{msg}".encode("utf-8"))
                elif "clear downloads" in recieve:
                    self.clear_downloads(nested=True)
                    msg = json.dumps(self.status, indent=4, sort_keys=True)+"\n"
                    client.send(msg.encode("utf-8"))
                elif "get downloads" in recieve:
                    msg = json.dumps(self.status, indent=4, sort_keys=True)+"\n"
                    client.send(msg.encode("utf-8"))
                elif "clear provisioning" in recieve:
                    self.clear_provisioning(nested=True)
                    msg = json.dumps(
                        self.provdb.recall(), indent=4, sort_keys=True
                    )
                    client.send(f"{msg}\n".encode("utf-8"))
                else:
                    interactive = True

    def _gen_animation(self):
        l = ["\\", "|", "/", "-"]
        index = 0
        while True:
            if index == 3:
                yield l[index]
                index = 0
            else:
                yield l[index]
                index += 1

    def get_live_status(self, client):
        """Tracking function"""
        data = []
        client.send("get downloads\n".encode("utf-8"))
        time.sleep(0.1)
        d = client.recv(100000)
        d = json.loads(d)
        dlist = list(d)
        dlist.sort(reverse=True)
        for dload in dlist[:20]:
            data.append(d[dload])
        return make_table(['time', 'ipaddr', 'filename', 'filesize', 'bytessent', 'percent', 'rate', 'active'], data)

    def show_downloads_live(self, args):
        """Tracking function"""
        _ = args
        s = self.screen()
        ani = self._gen_animation()
        client = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        try:
            client.connect(('localhost', 10000))
        except ConnectionRefusedError:
            print("ZTP server is not running or IPC listener is broken.")
            sys.exit()

        try:
            while True:
                table = self.get_live_status(client)
                s.write(table+next(ani))
        except KeyboardInterrupt:
            curses.echo()
            curses.nocbreak()
            curses.endwin()
            sys.exit()

    def show_dhcp_leases(self, mode="current"):
        """Tracking function"""
        dleases = self.dhcplease_class()
        leases = dleases.get(mode)
        data = []
        for lease in leases.values():
            data.append(lease)
        return make_table(['ethernet', 'ip', 'start', 'end', 'state', 'uid'], data)

    def check_integrations(self, provdata):
        """Tracking function"""
        if provdata["Status"] == "Complete":
            message = integration_message({
                "ip": provdata["IP Address"],
                "tempid": provdata["Temp ID"],
                "mac": provdata["MAC Address"],
                "realid": provdata["Real IDs"],
                "keystore": provdata["Matched Keystore"],
                "status": "Complete",
                "file": None
                })
            integrations.send(message)

    def provision(self, data):
        """Tracking function"""
        current = self.provdb.recall()
        for tstamp in current:  # For each ID in provdb
            if data["Temp ID"] == current[tstamp]["Temp ID"]:  # If the temp IDs match
                for attrib in data:  # For each reported attribute
                    if data[attrib]:  # If the attribute has a value
                        current[tstamp][attrib] = data[attrib]  # Update the provdb
                self.provdb(current)
                self.check_integrations(current[tstamp])

                return  # Return to prevent further execution

        # To prevent multiple provdb entries when multiple requests
        for tstamp in current:
            if "IP Address" in data:
                if data["IP Address"] == current[tstamp]["IP Address"]:
                    if float(data["Timestamp"]) - float(current[tstamp]["Timestamp"]) < 60:
                        for attrib in data:  # For each reported attribute
                            if data[attrib]:  # If the attribute has a value
                                current[tstamp][attrib] = data[attrib]  # Update the provdb
                        self.provdb(current)
                        self.check_integrations(current[tstamp])

                        return  # Return to prevent further execution

        # If the tempid was not in provdb
        dhcpinfo = self.prov_get_mac(data["IP Address"])
        if dhcpinfo:
            data["MAC Address"] = dhcpinfo[0]
        current.update({data["Timestamp"]: data})  # Add the entry with data
        self.provdb(current)

    def clear_provisioning(self, nested=False):
        """Tracking function"""
        if nested:
            self.provdb({})
            self.store({})
        if not nested:
            try:
                client = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
                client.connect(('localhost', 10000))
                print("Service Running. Clearing provisioning with IPC")
                time.sleep(0.1)
                client.send("clear provisioning\n".encode("utf-8"))
                time.sleep(0.1)
                client.send("exit\n".encode("utf-8"))
                time.sleep(0.1)
                client.close()
            except socket.error:
                print("Service not running. Clearing provisioning.")
                try:
                    self.provdb({})
                    self.store({})
                except PermissionError:
                    print("TASK ABORTED: Error writing PDB. Try 'sudo'")

    def show_provisioning(self):
        """Tracking function"""
        data = self.provdb.recall()
        tabledata = []

        tlist = []
        for timestamp in data:
            tlist.append(timestamp)
        tlist.sort(reverse=True)

        for each in tlist:
            if isinstance(data[each]["Real IDs"], dict):
                real = ""
                for real_id in data[each]["Real IDs"]:
                    if data[each]["Real IDs"][real_id]:
                        if real == "":
                            real += data[each]["Real IDs"][real_id]
                        else:
                            real += "," + data[each]["Real IDs"][real_id]
                data[each]["Real IDs"] = real
            data[each]["Timestamp"] = time.strftime(
                '%Y-%m-%d %H:%M:%S', time.localtime(float(data[each]["Timestamp"]))
            )
            tabledata.append(data[each])
        return make_table(
            [
                "Timestamp", "IP Address", "Temp ID", "MAC Address",
                "Real IDs", "Matched Keystore", "Status"
            ],
            tabledata
        )

    def prov_get_mac(self, ip):
        """Tracking function"""
        dleases = self.dhcplease_class()
        leases = dleases.get("current")
        for lease in leases.values():
            if lease["ip"] == ip:
                mac = lease["ethernet"]
                uid = lease["uid"]
                return [mac, uid]
        return None

class persistent_store:
    """Persistent storage of tracked data."""
    def __init__(self, dbid):
        self._file = "/etc/ztp/pdb"
        self._dbid = dbid
        self._running = {}
        self._read()

    def __call__(self, data):
        self._read()
        self._running = data
        self._write()

    def recall(self):
        """PDB function"""
        self._read()
        return self._running

    def _write(self):
        fulldb = self._pull_full_db()  # Pull a full copy of the db
        fulldb.update({self._dbid: self._running})  # Update it
        rawout = json.dumps(fulldb, indent=4, sort_keys=True)
        with open(self._file, "w", encoding="utf8") as f:
            f.write(rawout)

    def _create_blank(self):
        with open(self._file, "w", encoding="utf8") as f:
            f.write("{}")

    def _read(self):
        data = self._pull_full_db()
        try:
            self._running = data[self._dbid]
        except KeyError:
            self._write()

    def _pull_full_db(self):
        try:
            with open(self._file, "r", encoding="utf8") as f:
                rawdata = f.read()
        except IOError:
            log.info("Persistent store file missing. Creating new file.")
            self._create_blank()
            with open(self._file, "r", encoding="utf8") as f:
                rawdata = f.read()

        try:
            result = json.loads(rawdata)
        except json.decoder.JSONDecodeError:
            log.info("Persistent store damaged. Creating new file.")
            self._create_blank()
            with open(self._file, "r", encoding="utf8") as f:
                rawdata = f.read()
            result = json.loads(rawdata)

        return result

class integration_spark:
    """Integration for Cisco Webex Teams"""
    name = "spark"
    options = ["api-key", "roomId", "toPersonEmail", "toPersonId"]
    def __init__(self, cfg, setup=False):
        self.config = cfg
        if not setup:
            self.me = self._get("https://api.ciscospark.com/v1/people/me")

    def _get(self, url, payload=None):
        headers = {'Authorization': "Bearer "+self.config["api-key"], 'Content-Type': 'application/json'}
        response = requests.get(url=url, headers=headers, params=payload, timeout=30)
        return self._decode(response)

    def _post(self, url, payload):
        payload = MultipartEncoder(fields=payload)
        headers = {'Authorization': "Bearer "+self.config["api-key"], 'Content-Type': payload.content_type}
        response = requests.post(url=url, headers=headers, data=payload, timeout=30)
        return self._decode(response)

    def _decode(self, response):
        if response.status_code != 200:
            data = f"\n\t{str(response.status_code)}\n{response.text}"
            raise ValueError(f"Failure from server: {data}")
        text = None
        if response.text:
            text = json.loads(response.text)
        return text

    def _rooms(self):
        return self._get("https://api.ciscospark.com/v1/rooms")

    def _get_destination(self):
        for option in self.options[1:]:
            if option in self.config:
                return {option: self.config[option]}
        return None

    def send(self, message):
        """Webex integration function"""
        log.info("Processing message for object (%s)", self.config["objname"])
        data = self._get_destination()
        if not data:
            raise ValueError("Invalid or Unknown Integration Destination")
        if message.file is not None:
            sendfile = io.StringIO(message.file.data)
            data.update(
                {
                    'files': (
                        f"{message.file.filename}.txt",
                        sendfile,
                        "text/plain")
                }
            )
        txtmsg = f"""------------------------------
## **FreeZTP Provisioning ({self.config["objname"]})**
- Timestamp: **{message.timestamp}**
- IP: **{message.ip}**
- Temp ID: **{message.tempid}**
- MAC Address: **{message.mac}**
- Real ID: **{message.realid}**
- Matched Keystore: **{message.keystore}**
------------------------------"""
        data.update({"markdown": txtmsg})
        _ = self._post("https://api.ciscospark.com/v1/messages", data)
        log.info("Message delivery for (%s) complete", self.config["objname"])

    def setup(self):
        """Webex integration function"""
        print("""
        Spark Integration Wizard Overview:
        -----------------------------------------------------------------------
            You must provide an API key (api-key). Once that is provided, you can select
            one of the below destinations for your update messages:
                - roomId
                - toPersonEmail
                - toPersonId""")
        akey = input("Enter your Cisco Spark API Key > ")
        self.config.update({"api-key": akey})  # Update API key entry
        print("Testing API Key:")
        print(make_table(["displayName", "emails"], [self._get("https://api.ciscospark.com/v1/people/me")])+"\n\n")
        opts = [{"destination type": entry} for entry in self.options[1:]]
        dtype = integrations.table_select(["destination type"], opts, "Select a Destination Type")
        value = ""
        if dtype["destination type"] == "roomId":
            rooms = self._rooms()["items"]
            selection = integrations.table_select(["title"], rooms, "Select a Room")
            value = selection["id"]
        elif dtype["destination type"] == "toPersonEmail":
            value = input(f"Enter the {dtype["destination type"]} value > ")
        elif dtype["destination type"] == "toPersonId":
            value = input(f"Enter the {dtype["destination type"]} value > ")
        self.config.update({dtype["destination type"]: value})
        return self.config

class integration_power_automate:
    """Integration for Microsoft Power Automate (via Azure WebHook)"""
    name = 'powerautomate'
    options = ['url']
    def __init__(self, cfg, setup=False):
        _ = setup
        self.config = cfg
        self.appfilename = (os.path.basename(__file__).lower())
        self.hostfqdn = (socket.getfqdn().lower())
        self.src_id = self.appfilename + '.' + self.hostfqdn
        self.msgtype = 'status'

    def _post(self, url, payload):
        headers = {'Content-Type': 'application/json'}
        data = json.dumps(payload)
        response = requests.post(url=url, headers=headers, data=data, timeout=30)
        return self._decode(response)

    def _decode(self, response):
        if response.status_code not in range (200,299):
            data = f"\n\t{str(response.status_code)}\n{response.text}"
            raise ValueError(f"Failure from server: {data}")
        text = None
        if response.text:
            text = json.loads(response.text)
        return text

    def send(self, message):
        """PowerAutomate integration function"""
        log.info("Processing message for object (%s)", self.config["objname"])
        msgdict = {}
        if not self.config['url']:
            log.warning("ERROR: Invalid or Unknown Integration Destination")
            raise ValueError("Invalid or Unknown Integration Destination")
        if message.file is not None:
            msgdict.update({'file-data': message.file.data})
            msgdict.update({'file-name': f'{message.keystore}.txt'})
        htmlmsg = (
            '<p><strong>freeZTP Provisioning</strong></p>'
            '<ul><li>Matched Keystore: ' + message.keystore + '</li>'
            '<li>Real ID: ' + str(message.realid) + '</li>'
            '<li>IP: ' + message.ip + '</li>'
            '<li>Temp ID: ' + message.tempid + '</li></ul>'
            '<span style="display: none">'
        )
        msgdict.update({'message': htmlmsg})
        msgdict.update({'src-id': self.src_id})
        msgdict.update({'type': self.msgtype})
        _ = self._post(self.config['url'], msgdict)
        log.info("Message delivery for (%s) complete", self.config["objname"])

    def setup(self):
        """PowerAutomate integration function"""
        print(
            'Microsoft Power Automate Integration Wizard Overview:\r\n'
            '-----------------------------------------------------------------\r\n'
            'The flow trigger "When a HTTP request is received" will create\r\n'
            'an Azure Webhook URL. Please provide the URL. This integration\r\n'
            'sends a JSON string to the target URL in this format:\r\n'
            '{\r\n'
            '    "src-id": "<scriptname>.<hostfqdn>",\r\n'
            '    "type": "status",\r\n'
            '    "message": "[HTML Formatted Message]",\r\n'
            '    "file-name": "<keystore_id>.txt",\r\n'
            '    "file-data": "[Full Config Text]"\r\n'
            '}\r\n'
            '\r\n'
        )
        url = input("Enter your Power Automate Webhook URL.> ")
        self.config.update({"url": url})  # Update API key entry
        return self.config

class integration_message:
    """General message format for integrations."""
    def __init__(self, data=None):
        if data is None:
            data = {}
        self.timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
        self.ip = None  # String
        self.tempid = None  # String
        self.mac = None  # String
        self.realid = None  # String
        self.keystore = None  # String
        self.status = None  # String
        self.file = None  # File-like object
        self.update(data)

    def update(self, data):
        """Integration function"""
        for key in data:
            if key in self.__dict__:
                self.__dict__[key] = data[key]

class integration_main:
    """Core class for integrations"""
    mods = {
        integration_spark.name: integration_spark,
        integration_power_automate.name: integration_power_automate
    }
    def __init__(self):
        self.loaded = False
        self.targets = {}
        self._load()

    def _load(self):
        log.info("Initializing integrations, if present.")
        for target in config.running["integrations"]:
            if "type" not in config.running["integrations"][target]:
                log.warning("Cannot load integration %s. Config is flawed or" \
                            " incomplete.", target)
                continue

            typ = config.running["integrations"][target]["type"]
            if typ not in self.mods:
                log.warning("Cannot load integration %s. Unrecognized type, " \
                            "%s.", target, typ)
                continue

            cfg = {"objname":target}
            cfg.update(config.running["integrations"][target])
            self.targets.update({target: self.mods[typ](cfg)})
            log.info("Integration object (%s) loaded to targets successfully",
                     target)

    def send(self, message, thread=False):
        """Integration function"""
        if not thread:
            log.info("Starting initialization thread to wait for files")
            t = threading.Thread(target=self.send, args=(message,True))
            t.daemon = True
            t.start()
        else:
            found = False
            while not found:
                for file in tracking.files:
                    if message.tempid in file.filename:
                        message.file = file
                        found = True
                time.sleep(1)
            for target, item in self.targets.items():
                log.info("Kicking off thread for integration (%s)", target)
                thread = threading.Thread(target=item.send, args=(message,))
                thread.daemon = True
                thread.start()

    def table_select(self, columnorder, tabdata, message):
        """Integration function"""
        index = 1
        lookup = {}
        for option in tabdata:
            option.update({"#": str(index)})
            lookup.update({str(index): option})
            index += 1
        columnorder = ["#"] + columnorder
        print(make_table(columnorder, tabdata))
        selection = input(message+" [1] ")
        if not selection:
            selection = "1"
        elif selection not in lookup:
            print(f"Invalid selection ({selection})")
            sys.exit()
        del lookup[selection]["#"]
        return lookup[selection]

    def setup(self, objname):
        """Integration function"""
        try:
            typ = config.running["integrations"][objname]["type"]
        except KeyError:
            modtab = [{"name": mod} for mod in self.mods]
            typ = self.table_select(["name"], modtab, "Select an integration type")["name"]
        cfg = {"type": typ}
        new_integration = self.mods[typ](cfg, setup=True)
        newintcfg = new_integration.setup()
        config.running["integrations"].update({objname: newintcfg})
        config.save()
        print("New Integration Config Saved!")

    def test(self, objname):
        """Integration function"""
        if objname not in config.running["integrations"]:
            print(f"Integration object ({objname}) does not exist!")
        else:
            # Temporarily raise console logging level
            old_log_lvl = change_console_logging(logging.INFO)

            typ = config.running["integrations"][objname]["type"]
            cfg = {"objname": objname}
            cfg.update(config.running["integrations"][objname])
            intgobj = self.mods[typ](cfg)
            testfile = ztp_dyn_file(
                "testconfig", "127.0.0.1",
                "65000",data="This is a\ntest configuration",
                track=False
            )
            message = integration_message({
                "ip": "127.0.0.1",
                "tempid": "ZTP-TESTING123",
                "mac": "aa:bb:cc:dd:ee",
                "realid": {'OIDNAME': 'SERIAL12345'},
                "keystore": "NO_KEYSTORE",
                "status": "testing",
                "file": testfile
                })
            intgobj.send(message)

            # Return console logging to previous state
            _ = change_console_logging(old_log_lvl)

class external_keystore_csv:
    """CLI helper class"""
    name = "csv"
    options = ["file"]

class external_keystore_main:
    """External keystore handling class"""
    mods = {
        external_keystore_csv.name: external_keystore_csv
    }
    def __init__(self):
        self.data = {
            "keyvalstore": {},
            "idarrays": {},
            "associations": {}
        }

    def export(self, filename):
        """External keystore function"""
        headers = [
            "keystore_id",
            "association"
        ]
        idarray_count = 1
        for idarray in config.running["idarrays"]:
            idarray_count = max(
                idarray_count,
                len(config.running["idarrays"][idarray])
            )
        for each in range(1, idarray_count+1):
            headers.append("idarray_"+str(each))
        for keystore_id in config.running["keyvalstore"]:
            for key in config.running["keyvalstore"][keystore_id]:
                if key not in headers:
                    headers.append(key)
        tabledata = []
        for keystore_id in config.running["keyvalstore"]:
            rowdata = {"keystore_id": keystore_id}
            if keystore_id in config.running["associations"]:
                rowdata.update({"association": config.running["associations"][keystore_id]})
            if keystore_id in config.running["idarrays"]:
                array_num = 1
                for value in config.running["idarrays"][keystore_id]:
                    rowdata.update({"idarray_"+str(array_num): value})
                    array_num += 1
            for key in config.running["keyvalstore"][keystore_id]:
                rowdata.update({key: config.running["keyvalstore"][keystore_id][key]})
            tabledata.append(rowdata)

        with open(filename, "w", encoding="utf8") as csvfile:
            writer = csv.DictWriter(csvfile, fieldnames=headers)
            writer.writeheader()
            for row in tabledata:
                writer.writerow(row)

    def test(self, objname):
        """External keystore function"""
        if objname not in config.running["external-keystores"]:
            print(f"External-keystore object ({objname}) does not exist!")
            sys.exit()

        if "file" not in config.running["external-keystores"][objname]:
            print(f"External-keystore object ({objname}) has no file defined!")
            sys.exit()

        filename = config.running["external-keystores"][objname]["file"]
        if not os.path.isfile(filename):
            print(f"Cannot find file ({filename})")
            sys.exit()

        with open(filename, "r", encoding="utf8") as csvfile:
            reader = csv.DictReader(csvfile)
            keystore_commands = []
            idarray_commands = []
            association_commands = []
            for row in reader:
                if "keystore_id" not in row:
                    print("ERROR: Cannot find required header 'keystore_id'")
                    sys.exit()
                ks_id = row["keystore_id"]
                array_keys = []
                for key in reader.fieldnames:
                    if row[key]:
                        if key == "association":
                            association_commands.append(f"ztp set association id {ks_id} template {row[key]}")
                        elif key[:7] == "idarray":
                            array_keys.append(row[key])
                        else:
                            if " " in key:
                                key = f"'{key}'"
                            if " " in row[key]:
                                row[key] = f"'{row[key]}'"
                            keystore_commands.append(f"ztp set keystore {ks_id} {key} {row[key]}")
                if array_keys:
                    key_set = " ".join(array_keys)
                    idarray_commands.append(f"ztp set idarray {ks_id} {key_set}")
                keystore_commands.append("#")

        print("#\n#\n#")
        for cmd in keystore_commands:
            print(cmd)
        print("#\n#")
        for cmd in idarray_commands:
            print(cmd)
        print("#\n#\n#")
        for cmd in association_commands:
            print(cmd)
        print("#\n#\n#")
        self.load()

    def load(self):
        """External keystore function"""
        keyvalstore = {}
        idarrays = {}
        associations = {}
        log.debug("Starting load of external-keystores")

        for ext_ks, data in config.running["external-keystores"].items():
            log.debug("Verifying config for external keystore '%s'", ext_ks)
            if "file" not in data.keys():
                log.debug(
                    "Incomplete config. External keystore '%s' has no file "
                    "defined.", ext_ks
                )
                continue

            if not os.path.exists(data["file"]):
                log.warning(
                    "Cannot find external keystore file '%s'", data["file"]
                )
                continue

            log.debug("Parsing external-keystore '%s'", ext_ks)

            with open(data["file"], "r", encoding="utf8") as csvfile:
                reader = csv.DictReader(csvfile, restkey="spam")
                headers = reader.fieldnames
                if "keystore_id" not in headers:
                    log.warning(
                        "External-keystore '%s' is missing mandatory header "
                        "'keystore_id'. Ingest skipped.", ext_ks
                    )
                    continue

                for row in reader:
                    ks_id = row["keystore_id"]
                    array_values = []
                    unordered_arrays = {}
                    ordered_keys = []
                    for key in row:
                        if key == "association":
                            associations.update({ks_id: row[key]})

                        if key[:7] == "idarray":
                            array_values.append(row[key])
                            if ks_id not in keyvalstore:
                                keyvalstore.update({ks_id:{}})
                            keyvalstore[ks_id].update({key: row[key]})
                            unordered_arrays.update({key: row[key]})

                        if key == "spam":
                            log.debug(
                                "Row %s has data without headers. Discarding "
                                "%s", reader.line_num, row["spam"]
                            )

                        else:
                            if ks_id not in keyvalstore:
                                keyvalstore.update({ks_id:{}})
                            keyvalstore[ks_id].update({key: row[key]})

                    if array_values:
                        idarrays.update({ks_id:array_values})

                    if unordered_arrays:
                        ordered_array_keys = list(unordered_arrays)
                        ordered_array_keys.sort()
                        for key in ordered_array_keys:
                            ordered_keys.append(unordered_arrays[key])
                    keyvalstore[ks_id].update({"idarray": ordered_keys})

                log.info(
                    "Read %s records from keystore %s", reader.line_num, ext_ks
                )
        self.data = {
            "keyvalstore": keyvalstore,
            "idarrays": idarrays,
            "associations": associations,
        }

class external_templates_main:
    """External template handling class"""
    def __init__(self):
        self.templates = {}
    def load(self):
        """External template function"""
        for template_name in config.running["external-templates"]:
            filepath = config.running["external-templates"][template_name]["file"]
            if os.path.isfile(filepath):
                log.debug("Loading template (%s) from file (%s)", template_name, filepath)
                with open(filepath, "r", encoding="utf8") as f:
                    data = f.read()
                self.templates.update({template_name: data})
            else:
                log.debug("ERROR: Cannot find template file (%s)", filepath)

def start_tftp():
    """
    TFTP Server main entry. Starts the TFTP server listener and is the main
    program loop. It is started with the ztp_dyn_file class passed in as the
    dynamic file function.
    """
    log.info("Starting Up TFTPy")

    try:
        server = tftpy.TftpServer(
            config.running["tftproot"],
            dyn_file_func=interceptor
        )

    except tftpy.TftpShared.TftpException:
        log.warning("ERROR: TFTP Root path doesn't exist. Creating...")
        subprocess.run(
            ["mkdir", "-p", config.running["tftproot"]],
            capture_output=False, check=True
        )
        server = tftpy.TftpServer(
            config.running["tftproot"],
            dyn_file_func=interceptor
        )

    logging.getLogger("tftpy").setLevel(logging.WARNING)
    server.listen(listenip="", listenport=69)
    log.info("Started up successfully")


def cat_list(listname):
    """
    Concatenate a list of words into a space-seperated string
    """
    result = ""
    counter = 0
    for _ in listname:
        result = result + listname[counter].lower() + " "
        counter = counter + 1
    result = result[:len(result) - 1:]
    return result


def interpreter():
    """
    Main CLI interpreter and helper function. Entry point for the app.
    """
    arguments = cat_list(sys.argv[1:])
    if arguments == "run":
        init_logging(log_file=LOG_FILE, file_level=F_LEV, console_level=C_LEV)
    else:
        # Minimize logging for all other commands
        init_logging(log_file=None, file_level=None, console_level=logging.WARNING)

    if len(absent_modules) > 0:
        mod_list = ", ".join(absent_modules)
        if arguments == "run":
            log.critical("External modules failed to load: %s", mod_list)
            sys.exit()
        elif arguments in ["install", "upgrade"]:
            pass
        else:
            print_main_menu()
            print(f"\n\n#### External modules failed to load: {mod_list} ####")
            print("#### Run install ####")
            sys.exit()

    global osd
    osd = os_detect()

    ##### INSTALL #####
    if arguments == "install":
        print(f"\n{'#'*25}\nThis command will install FreeZTP {VERSION}?")
        try:
            answer = input("ARE YOU SURE? Type in 'CONFIRM' to proceed. > ")
        except KeyboardInterrupt:
            answer = ""
        if answer.lower() == "confirm":
            inst = installer()
            inst.copy_binary()
            inst.install_dependencies()
            inst.create_configfile()
            inst.install_completion()
            inst.install_tftpy()
            inst.disable_firewall()
            inst.create_service()
            inst.dhcp_setup()
            print("\nInstall complete! Logout and log back into SSH to activate auto-complete")
        else:
            print("\nInstall/upgrade cancelled")
        sys.exit()

    elif arguments == "upgrade":
        print(f"***** Are you sure you want to upgrade FreeZTP using version {VERSION}?*****")
        answer = input(">>>>> If you are sure you want to do this, type in 'CONFIRM' and hit ENTER >>>>")
        if answer.lower() == "confirm":
            inst = installer()
            inst.copy_binary()
            inst.install_completion()
            inst.create_service()
            # inst.minor_update_script()
            # inst.snmp_name_fix()
            print("\n")
            osd.service_control("status", "ztp")
            print("\n")
            print("\nInstall complete! Logout and log back into SSH to activate auto-complete\n")
        else:
            print("Install/upgrade cancelled")
        sys.exit()

    global config
    global integrations
    global external_keystores
    global external_templates
    log_mgmt = log_management()
    external_keystores = external_keystore_main()
    external_templates = external_templates_main()
    config = config_manager()
    config.load_external()

    ##### TEST #####
    if arguments == "test":
        pass

    ##### RUN #####
    elif arguments == "run":
        global cfact
        global cache
        cfact = config_factory()
        cache = file_cache()
        integrations = integration_main()
        log.info("Command to run received. Calling start_tftp")
        global tracking
        tracking = tracking_class()
        start_tftp()

    elif arguments in ["hidden", "hidden show"]:
        print("NOTE: These hidden commands are mostly meant to display information for use in TAB autocomplete")
        print(" - hidden reset-config                            |  Replace the ZTP config with the default configuration")
        print(" - hidden show keystores                          |  Show a list of configured keystores")
        print(" - hidden show keys <keystore>                    |  Show a list of configured keys under a keystore")
        print(" - hidden show idarrays                           |  Show a list of configured IDArrays")
        print(" - hidden show idarray members                    |  Show a list of members in an IDArray")
        print(" - hidden show idarray-nameoptions                |  Show a list of options for new or existing IDArrays")
        print(" - hidden show snmpoids                           |  Show a list of configured SNMP OIDs")
        print(" - hidden show templates                          |  Show a list of configured templates")
        print(" - hidden show external-templates                 |  Show a list of configured external-templates")
        print(" - hidden show associations                       |  Show a list of configured template associations")
        print(" - hidden show all_ids                            |  Show a list of all configured IDs (Keystores and IDArrays)")
        print(" - hidden show imagefiles                         |  Show a list of candidate imagefiles in the TFTP root directory")
        print(" - hidden show dhcpd-options                      |  Show a list of configured DHCPD options")
        print(" - hidden show dhcpd-option-types                 |  Show a list of allowed DHCP option types")
        print(" - hidden show dhcpd-option <opt_name>            |  Show the type for this option")
        print(" - hidden show dhcpd-scopes                       |  Show a list of configured DHCPD scopes")
        print(" - hidden show integrations                       |  Show a list of external integrations")
        print(" - hidden show integration-types                  |  Show a list of available integration types")
        print(" - hidden show integration-opts <svc_name>        |  Show a external integration key options")
        print(" - hidden show integration-keys <svc_name>        |  Show a list of keys configured on an integration")
        print(" - hidden show external-keystores                 |  Show a list of keys configured for external-keystores")
        print(" - hidden show external-keystore-types            |  Show a list of available external-keystore types")

    elif arguments == "hidden reset-config":
        inst = installer()
        inst.create_configfile()
    elif arguments == "hidden show keystores":
        config.hidden_list_ids()
    elif arguments[:16] == "hidden show keys" and len(sys.argv) >= 4:
        config.hidden_list_keys(sys.argv[4])
    elif arguments == "hidden show idarrays":
        config.hidden_list_arrays()
    elif arguments == "hidden show idarray members":
        config.hidden_list_array_members()
    elif arguments == "hidden show idarray-nameoptions":
        config.hidden_list_array_name_options()
    elif arguments == "hidden show snmpoids":
        config.hidden_list_snmpoid()
    elif arguments == "hidden show templates":
        config.hidden_list_templates()
    elif arguments == "hidden show external-templates":
        config.hidden_list_external_templates()
    elif arguments == "hidden show associations":
        config.hidden_list_associations()
    elif arguments == "hidden show all_ids":
        config.hidden_list_all_ids()
    elif arguments == "hidden show imagefiles":
        config.hidden_list_image_files()
    elif arguments == "hidden show dhcpd-options":
        config.hidden_list_dhcpd_options()
    elif arguments == "hidden show dhcpd-option-types":
        config.hidden_list_dhcpd_option_types()
    elif arguments[:24] == "hidden show dhcpd-option" and len(sys.argv) >= 4:
        config.hidden_show_dhcpd_option(sys.argv[4])
    elif arguments == "hidden show dhcpd-scopes":
        config.hidden_list_dhcpd_scopes()
    elif arguments == "hidden show integrations":
        config.hidden_list_integrations()
    elif arguments == "hidden show external-keystores":
        config.hidden_list_external_keystores()
    elif arguments == "hidden show integration-types":
        config.hidden_list_integration_types()
    elif arguments == "hidden show external-keystore-types":
        config.hidden_list_external_keystore_types()
    elif arguments[:28] == "hidden show integration-keys" and len(sys.argv) >= 4:
        config.hidden_show_integration_keys(sys.argv[4])
    elif arguments[:34] == "hidden show external-keystore-keys" and len(sys.argv) >= 4:
        config.hidden_show_external_keystore_keys(sys.argv[4])
    elif arguments[:28] == "hidden show integration-opts" and len(sys.argv) >= 4:
        config.hidden_show_integration_opts(sys.argv[4])
    elif arguments[:34] == "hidden show external-keystore-opts" and len(sys.argv) >= 4:
        config.hidden_show_external_keystore_opts(sys.argv[4])

    ##### SHOW #####
    elif arguments == "show":
        print(" - show (config|run) (raw)                        |  Show the current ZTP configuration")
        print(" - show status                                    |  Show the status of the ZTP background service")
        print(" - show version                                   |  Show the current version of ZTP")
        print(" - show log (tail) (<num_of_lines>)               |  Show or tail the log file")
        print(" - show downloads (live)                          |  Show list of TFTP downloads")
        print(" - show dhcpd leases (current|all|raw)            |  Show DHCPD leases")
        print(" - show provisioning                              |  Show list of provisioned devices")

    elif arguments in ["show config raw", "show run raw"]:
        subprocess.run(["more", "/etc/ztp/ztp.cfg"], capture_output=False, check=True)
    elif arguments in ["show config", "show run"]:
        config.show_config()
    elif arguments[:11] == "show config" and len(sys.argv) > 3:
        cfglist = config.show_config_section(sys.argv[3])
        print("#######################################################\n#")
        for line in cfglist:
            print(line)
        print("#\n#######################################################")
    elif arguments == "show status":
        print("\n")
        osd.service_control("status", "ztp")
        print("\n\n")
        osd.service_control("status", osd.DHCPSVC)
        print("\n")
    elif arguments == "show version":
        print(f"FreeZTP {VERSION}")
    elif arguments[:8] == "show log":
        log_mgmt.show(sys.argv)
    elif arguments[:19] == "show downloads live":
        tracking = tracking_class(client=True)
        tracking.show_downloads_live(sys.argv)
    elif arguments[:14] == "show downloads":
        tracking = tracking_class(client=True)
        print(tracking.show_downloads(sys.argv))
    elif arguments == "show dhcpd":
        print(" - show dhcpd leases (current|all|raw)            |  Show DHCPD leases")
    elif arguments == "show dhcpd leases":
        tracking = tracking_class(client=True)
        print(tracking.show_dhcp_leases())
    elif arguments == "show dhcpd leases raw":
        subprocess.run(["more", osd.DHCPLEASES], capture_output=False, check=True)
    elif arguments == "show dhcpd leases current":
        tracking = tracking_class(client=True)
        print(tracking.show_dhcp_leases())
    elif arguments == "show dhcpd leases all":
        tracking = tracking_class(client=True)
        print(tracking.show_dhcp_leases("all"))
    elif arguments == "show provisioning":
        tracking = tracking_class(client=True)
        print(tracking.show_provisioning())

    ##### SET #####
    elif arguments == "set":
        print("--------------------------------------------------- SETTINGS YOU PROBABLY SHOULDN'T CHANGE ---------------------------------------------------")
        print(" - set suffix <value>                                          |  Set the file name suffix used by target when requesting the final config")
        print(" - set initialfilename <value>                                 |  Set the file name used by the target during the initial config request")
        print(" - set community <value>                                       |  Set the SNMP community you want to use for target ID identification")
        print(" - set snmpoid <name> <value>                                  |  Set named SNMP OIDs to use to pull the target ID during identification")
        print(" - set initial-template <end_char>                             |  Set the initial configuration j2 template used for target identification")
        print(" - set tftproot <tftp_root_directory>                          |  Set the root directory for TFTP files")
        print(" - set imagediscoveryfile <filename>                           |  Set the name of the IOS image discovery file used for IOS upgrades")
        print(" - set file-cache-timeout <timeout>                            |  Set the timeout for cacheing of files. '0' disables caching.")
        print("--------------------------------------------------------- SETTINGS YOU SHOULD CHANGE ---------------------------------------------------------")
        print(" - set integration <svc_name> [parameters]                     |  Configure external integrations")
        print(" - set external-keystore <store_name> [parameters]             |  Configure an external keystore")
        print(" - set template <template_name> <end_char>                     |  Create/Modify a named J2 tempate which is used for the final config push")
        print(" - set external-template <template_name> [parameters]          |  Configure an external template")
        print(" - set keystore <id/arrayname> <keyword> <value>               |  Create a keystore entry to be used when merging final configurations")
        print(" - set idarray <arrayname> <id's>                              |  Create an ID array to allow multiple real ids to match one keystore id")
        print(" - set association id <id/arrayname> template <template_name>  |  Associate a keystore id or an idarray to a specific named template")
        print(" - set default-keystore (none|keystore-id)                     |  Set a last-resort keystore and template for when target identification fails")
        print(" - set global-keystore (none|keystore-id)                      |  Set a keystore to be injected into all merges")
        print(" - set default-template (none|template_name)                   |  Set a last-resort template for when no keystore/template association is found")
        print(" - set imagefile <binary_image_file_name>                      |  Set the image file name to be used for upgrades (must be in tftp root dir)")
        print(" - set image-supression <seconds-to-supress>                   |  Set the seconds to supress a second image download preventing double-upgrades")
        print(" - set delay-keystore <msec-to-delay>                          |  Set the miliseconds to delay the processing of a keystore lookup")
        print(" - set dhcpd-option <opt-name> code <code> type <field-type>   |  Configure DHCP options to be available to the DHCP server")
        print(" - set dhcpd <scope-name> [parameters]                         |  Configure DHCP scope(s) to serve IP addresses to ZTP clients")
        print(" - set logging [parameters]                                    |  Set up custom logging settings")
    elif arguments == "set suffix":
        print(" - set suffix <value>                             |  Set the file name suffix used by target when requesting the final config")
    elif arguments == "set initialfilename":
        print(" - set initialfilename <value>                    |  Set the file name used by the target during the initial config request")
    elif arguments == "set community":
        print(" - set community <value>                          |  Set the SNMP community you want to use for target ID identification")
    elif (arguments[:11] == "set snmpoid" and len(sys.argv) < 5) or arguments == "set snmpoid":
        print(" - set snmpoid <name> <value>                     |  Set named SNMP OIDs to use to pull the target ID during identification")
    elif arguments == "set initial-template":
        print(" - set initial-template <end_char>                |  Set the initial configuration j2 template used for target identification")
    elif arguments == "set tftproot":
        print(" - set tftproot <tftp_root_directory>             |  Set the root directory for TFTP files")
    elif arguments == "set imagediscoveryfile":
        print(" - set imagediscoveryfile <filename>              |  Set the name of the IOS image discovery file used for IOS upgrades")
    elif arguments == "set file-cache-timeout":
        print(" - set file-cache-timeout <timeout>               |  Set the timeout for cacheing of files. '0' disables caching.")
    elif (arguments[:15] == "set integration" and len(sys.argv) < 6) or arguments == "set integration":
        print(" - set integration <svc_name> [parameters]                     |  Configure external integrations")
        print("                                                                    Examples:")
        print("                                                                         - set integration ADMINSROOM type spark")
        print("                                                                         - set integration ADMINSROOM api-key $ucH@ran60mk3y")
        print("                                                                         - set integration ADMINSROOM roomId SOMEROOMID")
        print("                                                                         ")
        print("                                                                         - set integration DIRECTMSG type spark")
        print("                                                                         - set integration DIRECTMSG api-key $ucH@ran60mk3y")
        print("                                                                         - set integration DIRECTMSG toPersonEmail admin@company.com")
    elif (arguments[:21] == "set external-keystore" and len(sys.argv) < 6) or arguments == "set external-keystore":
        print(" - set external-keystore <store_name> [parameters]             |  Configure an external keystore")
        print("                                                                    Examples:")
        print("                                                                         - set external-keystore MYCSV type csv")
        print("                                                                         - set external-keystore MYCSV file '/home/user/mycsv.csv'")
        print("                                                                         - set external-keystore MYCSV mode offline")
    elif (arguments[:12] == "set template" and len(sys.argv) < 5) or arguments == "set template":
        print(" - set template <template_name> <end_char>        |  Set the final configuration j2 template pushed to host after discovery/identification")
    elif (arguments[:21] == "set external-template" and len(sys.argv) < 6) or arguments == "set external-template":
        print(" - set external-template <template_name> file <filepath>       |  Configure an external template")
    elif (arguments[:12] == "set keystore" and len(sys.argv) < 6) or arguments == "set keystore":
        print(" - set keystore <id/arrayname> <keyword> <value>  |  Create a keystore entry to be used when merging final configurations")
    elif (arguments[:11] == "set idarray" and len(sys.argv) < 5) or arguments == "set idarray":
        print(" - set idarray <arrayname> <id_#1> <id_#2> ...    |  Create an ID array to allow multiple real ids to match one keystore id")
    elif (arguments[:15] == "set association" and len(sys.argv) < 7) or arguments == "set association":
        print(" - set association id <id/arrayname> template <template_name>  |  Associate a keystore id or an idarray to a specific named template")
    elif (arguments[:20] == "set default-keystore" and len(sys.argv) < 4) or arguments == "default-keystore":
        print(" - set default-keystore (none|keystore-id)        |  Set a last-resort keystore and template for when target identification fails")
    elif (arguments[:19] == "set global-keystore" and len(sys.argv) < 4) or arguments == "global-keystore":
        print(" - set global-keystore (none|keystore-id)         |  Set a keystore to be injected into all merges")
    elif (arguments[:20] == "set default-template" and len(sys.argv) < 4) or arguments == "default-template":
        print(" - set default-template (none|template_name)      |  Set a last-resort template for when no keystore/template association is found")
    elif arguments == "set imagefile":
        print(" - set imagefile <binary_image_file_name>         |  Set the image file name to be used for upgrades (must be in tftp root dir)")
    elif arguments == "set image-supression":
        print(" - set image-supression <seconds-to-supress>      |  Set the seconds to supress a second image download preventing double-upgrades")
    elif arguments == "set delay-keystore":
        print(" - set delay-keystore <msec-to-delay>             |  Set the miliseconds to delay the processing of a keystore lookup")
    elif (arguments[:16] == "set dhcpd-option" and len(sys.argv) < 8) or arguments == "default-template":
        print(" - set dhcpd-option <opt-name> code <code> type <field-type>       |  Configure DHCP options to be available to the DHCP server")
        print("                                                                    Examples:")
        print("                                                                         - set dhcpd-option ztp-tftp-address code 150 type ip-address")
    elif arguments == "set dhcpd":
        print(" - set dhcpd <scope-name> [parameters]            |  Configure DHCP scope(s) to serve IP addresses to ZTP clients")
    elif (arguments[:11] == "set logging" and len(sys.argv) < 5) or arguments == "set logging":
        print(" - set logging merged-config-to-mainlog (enable|disable)           |  Enable or disable logging of final configs to the main log file")
        print(" - set logging merged-config-to-custom-file (<filepath>|disable)   |  Log your merged configs to a Jinja2 rendered custom file")
        print("                                                                    Examples:")
        print("                                                                         - set logging merged-config-to-mainlog disable")
        print("                                                                         - set logging merged-config-to-custom-file '/etc/ztp/merged-logs/{{ hostname }}'")
    elif arguments[:3] == "set" and len(sys.argv) >= 4:
        config.set(sys.argv)

    ##### CLEAR #####
    elif arguments == "clear":
        print(" - clear snmpoid <name>                           |  Delete an SNMP OID from the configuration")
        print(" - clear integration <svc_name> (all|<key>)       |  Delete an individual integration key or the whole object")
        print(" - clear external-keystore <name> (all|<key>)     |  Delete an individual external-keystore key or the whole object")
        print(" - clear template <template_name>                 |  Delete a named configuration template")
        print(" - clear external-template <template_name>        |  Delete a named external-template")
        print(" - clear keystore <id> (all|<keyword>)            |  Delete an individual key or a whole keystore ID from the configuration")
        print(" - clear idarray <arrayname>                      |  Delete an ID array from the configuration")
        print(" - clear association <id/arrayname>               |  Delete an association from the configuration")
        print(" - clear dhcpd-option <opt-name>                  |  Delete a configured DHCP option")
        print(" - clear dhcpd <scope-name>                       |  Delete a DHCP scope")
        print(" - clear log                                      |  Delete the logging info from the logfile")
        print(" - clear downloads                                |  Delete the list of TFTP downloads")
        print(" - clear provisioning                             |  Delete the list of provisioned devices")
    elif (arguments[:13] == "clear snmpoid" and len(sys.argv) < 4) or arguments == "clear snmpoid":
        print(" - clear snmpoid <name>                           |  Delete an SNMP OID from the configuration")
    elif (arguments[:17] == "clear integration" and len(sys.argv) < 5) or arguments == "clear integration":
        print(" - clear integration <svc_name> (all|<key>)       |  Delete an individual key or a whole keystore ID from the configuration")
    elif (arguments[:23] == "clear external-keystore" and len(sys.argv) < 5) or arguments == "clear external-keystore":
        print(" - clear external-keystore <name> (all|<key>)     |  Delete an individual external-keystore key or the whole object")
    elif (arguments[:14] == "clear template" and len(sys.argv) < 4) or arguments == "clear template":
        print(" - clear template <template_name>                 |  Delete a named configuration template")
    elif (arguments[:23] == "clear external-template" and len(sys.argv) < 4) or arguments == "clear external-template":
        print(" - clear external-template <template_name>        |  Delete a named external-template")
    elif (arguments[:14] == "clear keystore" and len(sys.argv) < 5) or arguments == "clear keystore":
        print(" - clear keystore <id> (all|<keyword>)            |  Delete an individual key or a whole keystore ID from the configuration")
    elif (arguments[:13] == "clear idarray" and len(sys.argv) < 4) or arguments == "clear idarray":
        print(" - clear idarray <arrayname>                      |  Delete an ID array from the configuration")
    elif (arguments[:17] == "clear association" and len(sys.argv) < 4) or arguments == "clear association":
        print(" - clear association <id/arrayname>               |  Delete an association from the configuration")
    elif (arguments[:18] == "clear dhcpd-option" and len(sys.argv) < 4) or arguments == "clear dhcpd-option":
        print(" - clear dhcpd-option <opt-name>                  |  Delete a configured DHCP option")
    elif (arguments[:11] == "clear dhcpd" and len(sys.argv) < 4) or arguments == "clear dhcpd":
        print(" - clear dhcpd <scope-name>                       |  Delete a DHCP scope")
    elif arguments[:13] == "clear snmpoid" and len(sys.argv) >= 4:
        config.clear(sys.argv)
    elif arguments[:17] == "clear integration" and len(sys.argv) >= 5:
        config.clear(sys.argv)
    elif arguments[:23] == "clear external-keystore" and len(sys.argv) >= 5:
        config.clear(sys.argv)
    elif arguments[:14] == "clear template" and len(sys.argv) >= 4:
        config.clear(sys.argv)
    elif arguments[:23] == "clear external-template" and len(sys.argv) >= 4:
        config.clear(sys.argv)
    elif arguments[:14] == "clear keystore" and len(sys.argv) >= 5:
        config.clear(sys.argv)
    elif arguments[:13] == "clear idarray" and len(sys.argv) >= 4:
        config.clear(sys.argv)
    elif arguments[:17] == "clear association" and len(sys.argv) >= 4:
        config.clear(sys.argv)
    elif arguments[:11] == "clear dhcpd" and len(sys.argv) >= 4:
        config.clear(sys.argv)
    elif arguments == "clear log":
        log_mgmt.clear()
        log.debug("Log file has been cleared")
        if not C_LEV:
            print("Log file has been cleared")
    elif arguments == "clear downloads":
        tracking = tracking_class(client=True)
        tracking.clear_downloads()
        log.debug("Downloads have been cleared")
        if not C_LEV:
            print("Downloads have been cleared")
    elif arguments == "clear provisioning":
        tracking = tracking_class(client=True)
        tracking.clear_provisioning()
        log.debug("Provisioning history has been cleared")
        if not C_LEV:
            print("Provisioning history has been cleared")

    ##### REQUEST #####
    elif arguments == "request":
        print(" - request merge-test <id>                        |  Perform a test jinja2 merge of the final template with a keystore ID")
        print(" - request initial-merge                          |  See the result of an auto-merge of the initial-template")
        print(" - request default-keystore-test                  |  Check that the default-keystore is fully configured to return a template")
        print(" - request snmp-test <ip-address>                 |  Run a SNMP test using the configured community and OID against an IP")
        print(" - request dhcp-option-125 (windows|cisco)        |  Show the DHCP Option 125 Hex value to use on the DHCP server for OS upgrades")
        print(" - request dhcpd-commit                           |  Compile the DHCP config, write to config file, and restart the DHCP service")
        print(" - request auto-dhcpd                             |  Automatically detect local interfaces and build DHCP scopes accordingly")
        print(" - request ipc-console                            |  Connect to the IPC print to run commands (be careful)")
        print(" - request integration-setup <svc_name>           |  Run the setup wizard for the module type configured on the object")
        print(" - request integration-test <svc_name>            |  Perform a test message push to a target integration object")
        print(" - request external-keystore-test <store_name>    |  Perform a test import of external-keystore data and print as set keystore config")
        print(" - request keystore-csv-export <file_name>        |  Export the current keystore, idarray, and association config as CSV")
    elif arguments == "request merge-test":
        print(" - request merge-test <id>                        |  Perform a test jinja2 merge of the final template with a keystore ID")
    elif arguments == "request dhcp-option-125":
        print(" - request dhcp-option-125 (windows|cisco)        |  Show the DHCP Option 125 Hex value to use on the DHCP server for OS upgrades")
    elif arguments == "request integration-setup":
        print(" - request integration-setup <svc_name>           |  Run the setup wizard for the module type configured on the object")
    elif arguments == "request integration-test":
        print(" - request integration-test <svc_name>            |  Perform a test message push to a target integration object")
    elif arguments == "request external-keystore-test":
        print(" - request external-keystore-test <store_name>    |  Perform a test import of external-keystore data and print as set keystore config")
    elif arguments == "request keystore-csv-export":
        print(" - request keystore-csv-export <file_name>        |  Export the current keystore, idarray, and association config as CSV")
    elif arguments == "request initial-merge":
        cfact = config_factory()
        tracking = tracking_class(client=True)
        cfact.request(config.running["initialfilename"], "10.0.0.1", test=True)
    elif arguments == "request default-keystore-test":
        cfact = config_factory()
        default = cfact.default_lookup()
        if default:
            cfact.merge_test(default, "final")
    elif arguments == "request snmp-test":
        print(" - request snmp-test <ip-address>                 |  Run a SNMP test using the configured community and OID against an IP")
    elif arguments[:18] == "request merge-test" and len(sys.argv) >= 4:
        cfact = config_factory()
        cfact.merge_test(sys.argv[3], "final")
    elif arguments[:17] == "request snmp-test" and len(sys.argv) >= 4:
        community = config.running["community"]
        oid = config.running["snmpoid"]
        print("\nHit CTRL+C to kill the SNMP query test")
        print(f"\nQuerying {sys.argv[3]} using community ({community}) and OID ({oid})\n")
        old_log_lvl = change_console_logging(logging.INFO)
        query = snmp_query(sys.argv[3], community, oid)
        while query.thread.is_alive():
            time.sleep(3)
        _ = change_console_logging(old_log_lvl)
        del old_log_lvl
    elif arguments[:23] == "request dhcp-option-125" and (sys.argv[3] == "cisco" or sys.argv[3] == "windows"):
        config.opt125(sys.argv[3])
    elif arguments == "request dhcpd-commit":
        config.dhcpd_commit()
    elif arguments == "request auto-dhcpd":
        config.auto_dhcpd()
    elif arguments == "request ipc-console":
        subprocess.run(["telnet", "localhost", "10000"], capture_output=False, check=True)
    elif arguments[:25] == "request integration-setup" and len(sys.argv) >= 4:
        integrations = integration_main()
        integrations.setup(sys.argv[3])
    elif arguments[:24] == "request integration-test" and len(sys.argv) >= 4:
        integrations = integration_main()
        integrations.test(sys.argv[3])
    elif arguments[:30] == "request external-keystore-test" and len(sys.argv) >= 4:
        external_keystores = external_keystore_main()
        external_keystores.test(sys.argv[3])
    elif arguments[:27] == "request keystore-csv-export" and len(sys.argv) >= 4:
        external_keystores = external_keystore_main()
        external_keystores.export(sys.argv[3])

    ##### SERVICE #####
    elif arguments == "service":
        print(" - service (start|stop|restart|status)            |  Start, Stop, or Restart the installed ZTP service")
    elif arguments in ["service start", "service freeztp start"]:
        log.warning("#########################################################")
        log.warning("Starting the ZTP Service")
        osd.service_control("start", "ztp")
        osd.service_control("status", "ztp")
        log.warning("#########################################################")
    elif arguments in ["service stop", "service freeztp stop"]:
        log.warning("#########################################################")
        log.warning("Stopping the ZTP Service")
        osd.service_control("stop", "ztp")
        osd.service_control("status", "ztp")
        log.warning("#########################################################")
    elif arguments in ["service restart", "service freeztp restart"]:
        log.warning("#########################################################")
        log.warning("Restarting the ZTP Service")
        osd.service_control("restart", "ztp")
        osd.service_control("status", "ztp")
        log.warning("#########################################################")
    elif arguments == "service dhcpd start":
        log.warning("#########################################################")
        log.warning("Starting the ZTP Service")
        osd.service_control("start", osd.DHCPSVC)
        osd.service_control("status", osd.DHCPSVC)
        log.warning("#########################################################")
    elif arguments == "service dhcpd stop":
        log.warning("#########################################################")
        log.warning("Stopping the ZTP Service")
        osd.service_control("stop", osd.DHCPSVC)
        osd.service_control("status", osd.DHCPSVC)
        log.warning("#########################################################")
    elif arguments == "service dhcpd restart":
        log.warning("#########################################################")
        log.warning("Restarting the ZTP Service")
        osd.service_control("restart", osd.DHCPSVC)
        osd.service_control("status", osd.DHCPSVC)
        log.warning("#########################################################")
    elif arguments == "service all start":
        log.warning("#########################################################")
        log.warning("Starting the ZTP Service")
        osd.service_control("start", "ztp")
        osd.service_control("start", osd.DHCPSVC)
        osd.service_control("status", "ztp")
        osd.service_control("status", osd.DHCPSVC)
        log.warning("#########################################################")
    elif arguments == "service all stop":
        log.warning("#########################################################")
        log.warning("Stopping the ZTP Service")
        osd.service_control("stop", "ztp")
        osd.service_control("stop", osd.DHCPSVC)
        osd.service_control("status", "ztp")
        osd.service_control("status", osd.DHCPSVC)
        log.warning("#########################################################")
    elif arguments == "service all restart":
        log.warning("#########################################################")
        log.warning("Restarting the ZTP Service")
        osd.service_control("restart", "ztp")
        osd.service_control("restart", osd.DHCPSVC)
        osd.service_control("status", "ztp")
        osd.service_control("status", osd.DHCPSVC)
        log.warning("#########################################################")
    elif arguments == "service status":
        osd.service_control("status", "ztp")
        osd.service_control("status", osd.DHCPSVC)

    ##### VERSION #####
    elif arguments == "version":
        print(f"FreeZTP {VERSION}")

    else:
        print_main_menu()

def print_main_menu():
    """Simple abstraction to print menu"""
    print("----------------------------------------------------------------------------------------------------------------------------------------------")
    print("                     ARGUMENTS                                 |                                  DESCRIPTIONS")
    print("----------------------------------------------------------------------------------------------------------------------------------------------")
    print(" - run                                                         |  Run the ZTP main program in shell mode begin listening for TFTP requests")
    print("----------------------------------------------------------------------------------------------------------------------------------------------")
    print(" - install                                                     |  Run the ZTP installer")
    print(" - upgrade                                                     |  Run the ZTP upgrade process to update the software")
    print("----------------------------------------------------------------------------------------------------------------------------------------------")
    print(" - show (config|run) (raw)                                     |  Show the current ZTP configuration")
    print(" - show status                                                 |  Show the status of the ZTP background service")
    print(" - show version                                                |  Show the current version of ZTP")
    print(" - show log (tail) (<num_of_lines>)                            |  Show or tail the log file")
    print(" - show downloads (live)                                       |  Show list of TFTP downloads")
    print(" - show dhcpd leases (current|all|raw)                         |  Show DHCPD leases")
    print(" - show provisioning                                           |  Show list of provisioned devices")
    print("----------------------------------------------------------------------------------------------------------------------------------------------")
    print("----------------------------------------------------------------------------------------------------------------------------------------------")
    print("--------------------------------------------------- SETTINGS YOU PROBABLY SHOULDN'T CHANGE ---------------------------------------------------")
    print(" - set suffix <value>                                          |  Set the file name suffix used by target when requesting the final config")
    print(" - set initialfilename <value>                                 |  Set the file name used by the target during the initial config request")
    print(" - set community <value>                                       |  Set the SNMP community you want to use for target ID identification")
    print(" - set snmpoid <name> <value>                                  |  Set named SNMP OIDs to use to pull the target ID during identification")
    print(" - set initial-template <end_char>                             |  Set the initial configuration j2 template used for target identification")
    print(" - set tftproot <tftp_root_directory>                          |  Set the root directory for TFTP files")
    print(" - set imagediscoveryfile <filename>                           |  Set the name of the IOS image discovery file used for IOS upgrades")
    print(" - set file-cache-timeout <timeout>                            |  Set the timeout for cacheing of files. '0' disables caching.")
    print("--------------------------------------------------------- SETTINGS YOU SHOULD CHANGE ---------------------------------------------------------")
    print(" - set integration <svc_name> [parameters]                     |  Configure external integrations (experimental)")
    print(" - set external-keystore <store_name> [parameters]             |  Configure an external keystore")
    print(" - set template <template_name> <end_char>                     |  Create/Modify a named J2 tempate which is used for the final config push")
    print(" - set external-template <template_name> [parameters]          |  Configure an external template")
    print(" - set keystore <id/arrayname> <keyword> <value>               |  Create a keystore entry to be used when merging final configurations")
    print(" - set idarray <arrayname> <id_#1> <id_#2> ...                 |  Create an ID array to allow multiple real ids to match one keystore id")
    print(" - set association id <id/arrayname> template <template_name>  |  Associate a keystore id or an idarray to a specific named template")
    print(" - set default-keystore (none|keystore-id)                     |  Set a last-resort keystore and template for when target identification fails")
    print(" - set global-keystore (none|keystore-id)                      |  Set a keystore to be injected into all merges")
    print(" - set default-template (none|template_name)                   |  Set a last-resort template for when no keystore/template association is found")
    print(" - set imagefile <binary_image_file_name>                      |  Set the image file name to be used for upgrades (must be in tftp root dir)")
    print(" - set image-supression <seconds-to-supress>                   |  Set the seconds to supress a second image download preventing double-upgrades")
    print(" - set delay-keystore <msec-to-delay>                          |  Set the miliseconds to delay the processing of a keystore lookup")
    print(" - set dhcpd-option <opt-name> code <code> type <field-type>   |  Configure DHCP options to be available to the DHCP server")
    print(" - set dhcpd <scope-name> [parameters]                         |  Configure DHCP scope(s) to serve IP addresses to ZTP clients")
    print(" - set logging [parameters]                                    |  Set up custom logging settings")
    print("----------------------------------------------------------------------------------------------------------------------------------------------")
    print("----------------------------------------------------------------------------------------------------------------------------------------------")
    print(" - clear snmpoid <name>                                        |  Delete an SNMP OID from the configuration")
    print(" - clear integration <svc_name> (all|<key>)                    |  Delete an individual integration key or the whole object")
    print(" - clear template <template_name>                              |  Delete a named configuration template")
    print(" - clear external-template <template_name>                     |  Delete a named external-template")
    print(" - clear keystore <id> (all|<keyword>)                         |  Delete an individual key or a whole keystore ID from the configuration")
    print(" - clear external-keystore <name> (all|<key>)                  |  Delete an individual external-keystore key or the whole object")
    print(" - clear idarray <arrayname>                                   |  Delete an ID array from the configuration")
    print(" - clear association <id/arrayname>                            |  Delete an association from the configuration")
    print(" - clear dhcpd-option <opt-name>                               |  Delete a configured DHCP option")
    print(" - clear dhcpd <scope-name>                                    |  Delete a DHCP scope")
    print(" - clear log                                                   |  Delete the logging info from the logfile")
    print(" - clear downloads                                             |  Delete the list of TFTP downloads")
    print(" - clear provisioning                                          |  Delete the list of provisioned devices")
    print("----------------------------------------------------------------------------------------------------------------------------------------------")
    print(" - request merge-test <id>                                     |  Perform a test jinja2 merge of the final template with a keystore ID")
    print(" - request initial-merge                                       |  See the result of an auto-merge of the initial-template")
    print(" - request default-keystore-test                               |  Check that the default-keystore is fully configured to return a template")
    print(" - request snmp-test <ip-address>                              |  Run a SNMP test using the configured community and OID against an IP")
    print(" - request dhcp-option-125 (windows|cisco)                     |  Show the DHCP Option 125 Hex value to use on the DHCP server for OS upgrades")
    print(" - request dhcpd-commit                                        |  Compile the DHCP config, write to config file, and restart the DHCP service")
    print(" - request auto-dhcpd                                          |  Automatically detect local interfaces and build DHCP scopes accordingly")
    print(" - request ipc-console                                         |  Connect to the IPC console to run commands (be careful)")
    print(" - request integration-setup <svc_name>                        |  Run the setup wizard for the module type configured on the object")
    print(" - request integration-test <svc_name>                         |  Perform a test message push to a target integration object")
    print(" - request external-keystore-test <store_name>                 |  Perform a test import of external-keystore data and print as set keystore config")
    print(" - request keystore-csv-export <file_name>                     |  Export the current keystore, idarray, and association config as CSV")
    print("----------------------------------------------------------------------------------------------------------------------------------------------")
    print(" - service (start|stop|restart|status|freeztp|dhcpd|all)       |  Start, Stop, or Restart the installed services")
    print("----------------------------------------------------------------------------------------------------------------------------------------------")
    print(" - version                                                     |  Show the current version of ZTP")
    print("----------------------------------------------------------------------------------------------------------------------------------------------")

def change_console_logging(new_lvl):
    """
    Alter console logging level temporarily. Allow additional visibility for
    specific commands.
        Parameters:
            new_lvl = Standard numeric value or logging module constant
        Returns
            old_lvl = Previous logging value (numeric)
    """
    old_lvl = None
    for handler in log.handlers:
        if not isinstance(handler, logging.FileHandler):
            old_lvl = handler.level
            handler.setLevel(new_lvl)
    return old_lvl

def init_logging(log_file, file_level, console_level=None):
    """
    Start up and configure logging
        Parameters:
            log_file = Log file location
            file_level = Logging level for file logging
            console_level = Logging level for console logging
    """
    global log
    # Create root logger object
    log = logging.getLogger()
    log.setLevel(logging.DEBUG)
    # Create formatter
    formatter = logging.Formatter(
        "%(asctime)s.%(msecs)03d %(levelname)s: %(module)s:%(funcName)s:"
        "%(lineno)s: %(message)s",
        "%Y-%m-%d %H:%M:%S"
    )

    # Create and configure file logging
    if file_level is not None:
        try:
            f_handler = logging.FileHandler(log_file)
        except PermissionError:
            print("FATAL: Permission Error: Cannot open log file. Ending program.")
            sys.exit()
        f_handler.setLevel(file_level)
        f_handler.setFormatter(formatter)
        log.addHandler(f_handler)

    # Create and configure console logging, if needed
    if console_level is not None:
        c_handler = logging.StreamHandler()
        c_handler.setLevel(console_level)
        c_handler.setFormatter(formatter)
        log.addHandler(c_handler)

if __name__ == "__main__":
    interpreter()
