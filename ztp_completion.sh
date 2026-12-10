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
bind 'set show-all-if-ambiguous on'