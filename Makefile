PLAYBOOK ?= .venv/bin/ansible-playbook
BOX ?=

.PHONY: help bootstrap build router reroll revert status lockdown unlock destroy

help:
	@echo "make bootstrap          install Ansible + collections into .venv"
	@echo "make build              build (or finish building) the whole lab"
	@echo "make router             re-apply the router (VPN clients, DHCP, firewall)"
	@echo "make reroll             new random flags on every box (reverts boxes first)"
	@echo "make revert BOX=<name>  revert one box (or BOX=all) to its exam-ready snapshot"
	@echo "make status             power state of every lab VM"
	@echo "make lockdown           cut the lab off from the internet (Kali is not affected)"
	@echo "make unlock             re-enable internet for the lab (needed to rebuild boxes)"
	@echo "make destroy            delete every lab VM (asks for confirmation)"

bootstrap:
	./bootstrap.sh

build:
	$(PLAYBOOK) site.yml

router:
	$(PLAYBOOK) playbooks/router.yml -e lab_router_keep_internet_mode=true

reroll:
	$(PLAYBOOK) playbooks/reroll.yml

revert:
	@test -n "$(BOX)" || (echo "usage: make revert BOX=<name|all>"; exit 2)
	oscp-lab revert $(BOX)

status:
	oscp-lab status

lockdown:
	$(PLAYBOOK) playbooks/lockdown.yml

unlock:
	$(PLAYBOOK) playbooks/lockdown.yml -e lab_internet_enabled=true

destroy:
	$(PLAYBOOK) playbooks/destroy.yml
