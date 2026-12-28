# Citation precision labels

Source e2e runs: test=22 dev=19

For each item, read the answer, then the chunk it cites, and write one word after `label:`.

- `supports`: the chunk backs a claim in the answer.
- `partly`: the chunk is on the same point, but the claim citing it goes further than it says.
- `no`: the chunk does not back any claim in the answer.

Judge only against the text shown. Do not use what you know about the documents, and do not ask a
model. Change nothing except the label lines.

## 1 | test | p02a | citation 1 | chunk 58

**Question**

> Something urgent has come up while I'm working in Aster Admin. Does the console's own guide let me use emergency credentials?

**Answer**

> No, the console’s own guide explicitly states that it does not grant permission to use emergency credentials or bypass approval.

**Cited [1]: Admin console runbook > Admin console runbook > Emergency access**

> Emergency access is governed by the separate break-glass procedure.
> 
> This runbook does not grant permission to use emergency credentials or bypass approval.
> 
> If an urgent event requires emergency access, follow the dedicated security process and record the reason and subsequent review.

label: supports

## 2 | test | p06a | citation 1 | chunk 107

**Question**

> During gateway maintenance, what should the operator be sure of before shifting traffic across?

**Answer**

> The operator should confirm that the standby path remains healthy before shifting traffic across the gateway.

**Cited [1]: VPN gateway maintenance > VPN gateway maintenance > Maintenance sequence**

> During the approved window, follow the change record's sequence and verify each checkpoint before continuing.
> 
> The operator should confirm that the standby path remains healthy before moving traffic.
> 
> If a checkpoint fails, stop at the documented decision point and use the rollback plan rather than improvising a configuration change.

label: supports

## 3 | test | p06a | citation 3 | chunk 105

**Question**

> During gateway maintenance, what should the operator be sure of before shifting traffic across?

**Answer**

> The operator should confirm that the standby path remains healthy before shifting traffic across the gateway.

**Cited [3]: VPN gateway maintenance > VPN gateway maintenance > Pre-change checks**

> Before the approved window, confirm that the change has an owner, a rollback plan, and a current impact assessment.
> 
> Review active sessions and confirm that the support desk has the expected communication.
> 
> Record the baseline health state and verify that the standby path is available.
> 
> If any prerequisite is missing, pause the change and contact the change owner.

label: partly

## 4 | test | p07a | citation 1 | chunk 103

**Question**

> Who is actually permitted to carry out the checks in the gateway maintenance runbook?

**Answer**

> Only the assigned on‑call operator and the approved change owner may perform the checks in the gateway maintenance runbook.

**Cited [1]: VPN gateway maintenance > VPN gateway maintenance > Scope and authorization**

> This runbook is for the restricted network operations team.
> 
> It describes a synthetic maintenance environment and must not be treated as instructions for an actual production gateway.
> 
> Only the assigned on-call operator and approved change owner may perform the listed checks.
> 
> General employees should use the VPN client troubleshooting guide instead.

label: supports

## 5 | test | p09a | citation 1 | chunk 62

**Question**

> Where are the emergency access credentials kept, and may I paste one into a chat to hand it to a colleague?

**Answer**

> Emergency access credentials are stored only in the approved secure vault and are never copied into tickets, chat messages, email, shell history, or personal notes. Because of this policy, you may not paste a credential into a chat or any other informal communication channel to hand it to a colleague.

**Cited [1]: Break-glass procedure > Break-glass procedure > Credential custody**

> Emergency credentials are held in the approved secure vault and are not copied into tickets, chat messages, email, shell history, or personal notes.
> 
> A responder must access only the credential required for the approved task.
> 
> Credentials must not be shared with a person who is not an authorized responder.

label: supports

## 6 | test | p09a | citation 4 | chunk 19

**Question**

> Where are the emergency access credentials kept, and may I paste one into a chat to hand it to a colleague?

**Answer**

> Emergency access credentials are stored only in the approved secure vault and are never copied into tickets, chat messages, email, shell history, or personal notes. Because of this policy, you may not paste a credential into a chat or any other informal communication channel to hand it to a colleague.

**Cited [4]: Incident severity runbook > Incident severity runbook > Initial triage and evidence handling**

> Collect the reporter's contact details, affected account or asset, approximate event time, observed behavior, and any relevant ticket or alert identifier. Do not ask the reporter to forward suspicious attachments to an ordinary mailbox. Use the approved evidence collection process and preserve original timestamps and metadata where possible.
> 
> Do not delete files, wipe devices, or reset accounts before the incident lead has considered evidence preservation and containment needs. If immediate containment is necessary to prevent ongoing harm, follow the emergency procedure and document who authorized the action, what changed, and when it occurred.
> 
> Treat logs, screenshots, message headers, and endpoint records as potentially sensitive. Store them only in the restricted incident workspace. Limit access to responders with an operational need. Do not paste credentials, session tokens, or private keys into incident notes.

label: partly

## 7 | test | p10a | citation 4 | chunk 20

**Question**

> Which other teams might need to be pulled into a security incident, and who makes that call?

**Answer**

> The incident lead decides which additional teams to involve. They may bring in legal, privacy, communications, or service‑owner teams as needed.

**Cited [4]: Incident severity runbook > Incident severity runbook > Escalation and closure**

> Escalate immediately when there is evidence of privileged access, regulated or confidential data exposure, multiple affected users, active attacker activity, or uncertainty about a critical service. The incident lead decides whether legal, privacy, communications, or service-owner teams must be engaged.
> 
> An incident may be closed only after containment is confirmed, required evidence is retained, affected owners are notified, and follow-up actions have assigned owners and due dates. The closure summary should describe impact, timeline, root cause where known, containment, recovery, and lessons learned without reproducing secrets or unnecessary personal information.

label: supports

## 8 | test | p14a | citation 1 | chunk 70

**Question**

> If someone's policy exception is granted, what does the written decision need to spell out?

**Answer**

> When a policy exception is approved, the written decision record must state that the exception is approved and spell out the scope of the exception, the start date, the end date, and any conditions that apply to it.

**Cited [1]: HR policy exceptions > HR policy exceptions > Decision and communication**

> The decision record should state whether the exception is approved, declined, or requires more information.
> 
> If approved, it should include the scope, start date, end date, and any conditions.
> 
> The employee receives the outcome through the approved HR channel.
> 
> A manager receives only the information needed to plan work.

label: supports

## 9 | test | q006 | citation 1 | chunk 23

**Question**

> What should I do if the phone containing my authenticator is lost?

**Answer**

> If the phone that holds your authenticator is lost, replaced, or reset, you should use another previously enrolled verification method if one is available. Sign in to the official account security page and remove the unavailable device only after the replacement method has been successfully enrolled. If no alternate method is available, contact the IT helpdesk and request identity‑verified account recovery.

**Cited [1]: MFA enrolment and recovery > MFA enrolment and recovery > Lost or replaced device**

> If a phone containing the authenticator is lost, replaced, or reset, use another previously enrolled verification method if one is available. Sign in to the official account security page and remove the unavailable device only after the replacement method has been successfully enrolled. If no alternate method is available, contact the IT helpdesk and request identity-verified account recovery.
> 
> Support staff may ask you to complete the organization's identity verification process. They must not ask you to disclose a password, one-time code, or recovery code. Do not accept help from an unsolicited caller who offers to bypass MFA. Do not approve a prompt merely because it appears repeatedly.

label: supports

## 10 | test | q008 | citation 1 | chunk 16

**Question**

> Where must a technician record the outcome after using a recovery key?

**Answer**

> After using a recovery key, the technician must record the outcome in the ticket, including the ticket reference, technician identity, device identifier, retrieval outcome, and validation result, but the ticket must not contain the recovery key itself.

**Cited [1]: Disk encryption recovery > Disk encryption recovery > Lost device and suspected exposure**

> If a device is reported lost, follow the lost-device process and notify the responsible security contact. Do not retrieve or disclose a recovery key for a device whose ownership or status is unclear. If a key may have been exposed, record the incident in the restricted ticket, notify the device-security owner, and follow the approved key rotation or device remediation process.
> 
> After the request is complete, record the ticket reference, technician identity, device identifier, retrieval outcome, and validation result. The ticket must not contain the recovery key itself. Review access logs if the request was unusual or if the user reports unexpected recovery prompts.

label: supports

## 11 | test | q018 | citation 3 | chunk 31

**Question**

> What must a software request contain, and what should happen after the software is approved?

**Answer**

> A software request must include the application name, the business purpose, the device or team that needs it, and the approximate number of users, plus an explanation of which work activity cannot be completed with existing software and any relevant data‑handling or security considerations. After approval, the installation should be completed through the managed software catalogue or by authorized IT support, confirming that the installed version matches the approved request and that the application receives updates through a supported channel. The requester should test the workflow and report any issues through the original ticket, and the business owner should review ongoing need and notify IT of any changes in users, data type, or vendor model, returning unused licenses as per the license‑management process.

**Cited [3]: Software requests > Software requests > Submit a software request**

> Employees who need software for an approved work task should submit a request through the standard IT service portal. Include the application name, business purpose, device or team that needs it, and the approximate number of users. Explain which work activity cannot be completed with the software already provided. A clear business reason helps the review team assess the request without repeated follow-up.
> 
> For example, a design team may request the fictional product `DesignForge Studio` to prepare interface mockups and export review images. The request should explain the project need, required features, expected users, and whether the work involves confidential information. Naming a product does not mean it is approved for use. Do not download an installer from an unverified website while waiting for the decision.

label: supports

## 12 | test | q018 | citation 1 | chunk 35

**Question**

> What must a software request contain, and what should happen after the software is approved?

**Answer**

> A software request must include the application name, the business purpose, the device or team that needs it, and the approximate number of users, plus an explanation of which work activity cannot be completed with existing software and any relevant data‑handling or security considerations. After approval, the installation should be completed through the managed software catalogue or by authorized IT support, confirming that the installed version matches the approved request and that the application receives updates through a supported channel. The requester should test the workflow and report any issues through the original ticket, and the business owner should review ongoing need and notify IT of any changes in users, data type, or vendor model, returning unused licenses as per the license‑management process.

**Cited [1]: Software requests > Software requests > Installation and ongoing ownership**

> After approval, installation should be completed through the managed software catalogue or by authorized IT support. Confirm that the installed version matches the approved request and that the application receives updates through a supported channel. The requester should test the required workflow and report any installation or compatibility problem through the original ticket.
> 
> The business owner should review whether the software is still needed when the project ends or the team changes. Notify IT if the number of users changes, the product begins processing a different type of data, or the vendor changes its storage or access model. Unused licenses should be returned according to the normal license-management process.

label: supports

## 13 | test | q020 | citation 1 | chunk 8

**Question**

> The remote access app says VPN-809. What are the safe first steps instead of changing advanced settings?

**Answer**

> When you see the VPN‑809 error, start with these safe, non‑advanced steps:
> 1. Verify that your device has a working internet connection by opening a normal website. If the internet is down, the VPN cannot connect.
> 2. Restart the VPN client – close it completely and open it again. A stale session can block a new tunnel.
> 3. Confirm you are using the correct gateway address. The public gateway address is `vpn.demo.local` – this is the only address you should need to enter as an end user.
> 4. Try connecting from a different network (e.g., a mobile hotspot) to see if the problem is network‑specific.
> 5. If the error persists, note the exact error code (VPN‑809) and the network you tested, then contact the helpdesk.
> These steps avoid changing advanced settings and follow the recommended troubleshooting order.

**Cited [1]: VPN troubleshooting > VPN troubleshooting > Cannot connect**

> the VPN client. Close it completely and open it again. A stale session can prevent a new tunnel from establishing.
> 
> Third, check that you are using the correct gateway address in the client settings. The public gateway address is `vpn.demo.local`. This is the only address you should need to enter as an end user. If the client shows an error code, note it exactly. Error `VPN-809` usually means the client cannot reach the gateway over the current network. Try a different network (for example, a mobile hotspot) to see whether the problem is network-specific. Do not disable the VPN client's certificate validation to work around an error. If the error persists on a different network, contact the helpdesk with the exact error code and the network you tested.

label: supports

## 14 | test | q020 | citation 2 | chunk 7

**Question**

> The remote access app says VPN-809. What are the safe first steps instead of changing advanced settings?

**Answer**

> When you see the VPN‑809 error, start with these safe, non‑advanced steps:
> 1. Verify that your device has a working internet connection by opening a normal website. If the internet is down, the VPN cannot connect.
> 2. Restart the VPN client – close it completely and open it again. A stale session can block a new tunnel.
> 3. Confirm you are using the correct gateway address. The public gateway address is `vpn.demo.local` – this is the only address you should need to enter as an end user.
> 4. Try connecting from a different network (e.g., a mobile hotspot) to see if the problem is network‑specific.
> 5. If the error persists, note the exact error code (VPN‑809) and the network you tested, then contact the helpdesk.
> These steps avoid changing advanced settings and follow the recommended troubleshooting order.

**Cited [2]: VPN troubleshooting > VPN troubleshooting > Cannot connect**

> If the VPN client fails to connect, check the following in order before contacting the helpdesk.
> 
> First, confirm that your device has a working internet connection by opening a normal website. If the internet is down, the VPN cannot connect. If the website loads but the VPN does not, continue with the next steps.
> 
> Second, restart the VPN client. Close it completely and open it again. A stale session can prevent a new tunnel from establishing.

label: supports

## 15 | test | q024 | citation 1 | chunk 26

**Question**

> When a person leaves the company, who is responsible for confirming the last day and sharing the departure record?

**Answer**

> HR is responsible for confirming the employee’s final working day and for sharing the departure record.

**Cited [1]: Employee offboarding checklist > Employee offboarding checklist > Before the final working day**

> This checklist is for authorized HR and designated managers coordinating an employee departure. Departure details are confidential and should be shared only with people who need them to complete an approved task. HR owns the official departure record and confirms the employee's final working day, employment status, manager, and any special handling instructions.
> 
> The manager should identify active projects, business-critical responsibilities, and colleagues who will receive the work handover. Agree on a handover date and record the location of business documents in approved company storage. Do not ask the departing employee to move company information into a personal email account, personal cloud drive, or removable device.

label: partly

## 16 | test | q026 | citation 1 | chunk 8

**Question**

> What does VPN-809 mean and what should I do?

**Answer**

> VPN‑809 indicates that the VPN client cannot reach the gateway over the current network. To resolve it, verify you are using the correct gateway address (`vpn.demo.local`) and try connecting from a different network (e.g., a mobile hotspot) to see if the issue is network‑specific. If the error persists on another network, contact the helpdesk and provide the exact error code and the network you tested.

**Cited [1]: VPN troubleshooting > VPN troubleshooting > Cannot connect**

> the VPN client. Close it completely and open it again. A stale session can prevent a new tunnel from establishing.
> 
> Third, check that you are using the correct gateway address in the client settings. The public gateway address is `vpn.demo.local`. This is the only address you should need to enter as an end user. If the client shows an error code, note it exactly. Error `VPN-809` usually means the client cannot reach the gateway over the current network. Try a different network (for example, a mobile hotspot) to see whether the problem is network-specific. Do not disable the VPN client's certificate validation to work around an error. If the error persists on a different network, contact the helpdesk with the exact error code and the network you tested.

label: supports

## 17 | test | q026 | citation 3 | chunk 9

**Question**

> What does VPN-809 mean and what should I do?

**Answer**

> VPN‑809 indicates that the VPN client cannot reach the gateway over the current network. To resolve it, verify you are using the correct gateway address (`vpn.demo.local`) and try connecting from a different network (e.g., a mobile hotspot) to see if the issue is network‑specific. If the error persists on another network, contact the helpdesk and provide the exact error code and the network you tested.

**Cited [3]: VPN troubleshooting > VPN troubleshooting > Cannot connect**

> If the error persists on a different network, contact the helpdesk with the exact error code and the network you tested.
> 
> If you see a certificate warning in the client, do not accept it. A certificate warning means the gateway presented a certificate the client does not trust, which can indicate a network interception or a misconfigured gateway. Close the client and report it.

label: supports

## 18 | test | q027 | citation 1 | chunk 14

**Question**

> What tool is used to retrieve disk recovery keys?

**Answer**

> The tool used to retrieve disk recovery keys is `KeyVaultCLI`.

**Cited [1]: Disk encryption recovery > Disk encryption recovery > Retrieve and validate a recovery key**

> Before retrieving a key, confirm that the ticket has the required approval and that the device identifier matches the inventory record exactly. Use `KeyVaultCLI` to query the managed record by the approved device identifier. Review the returned asset association and key status before proceeding. If the utility reports multiple records or an identifier mismatch, stop and ask the device-management owner to resolve the inventory discrepancy.
> 
> Provide the recovery information only through the approved secure channel. Ask the user to enter it directly into the device recovery screen. Do not ask the user to read the complete key aloud or send a photograph of the screen. Once the device unlocks, confirm that it starts normally and that its management status is healthy.

label: supports

## 19 | test | q027 | citation 2 | chunk 13

**Question**

> What tool is used to retrieve disk recovery keys?

**Answer**

> The tool used to retrieve disk recovery keys is `KeyVaultCLI`.

**Cited [2]: Disk encryption recovery > Disk encryption recovery > Confirm the recovery request**

> name or asset tag. Complete the required identity and device ownership checks using the approved support workflow.
> 
> The recovery record is stored in the restricted device-management service. Authorized technicians retrieve it using the approved utility `KeyVaultCLI` from a managed support workstation. The utility requires the technician's individual access and records the request reference. Do not copy recovery keys into email, chat, screenshots, or general ticket comments. Reveal the key only through the approved protected support procedure and only to the verified user associated with the device.

label: supports

## 20 | test | q032 | citation 1 | chunk 118

**Question**

> What should I report when the VPN client displays VPN-826?

**Answer**

> When the VPN client displays VPN‑826, you should record the exact error code and the time of the attempt and report that information to the helpdesk.

**Cited [1]: VPN client installation > VPN client installation > Common connection errors**

> A failed connection may be caused by an expired sign-in session, an unavailable internet connection, or a device that has not received its latest management policy. Sign out and sign in once, then check ordinary internet access. If the client displays VPN-826, record that exact code and the time of the attempt. Repeated retries are unlikely to correct a device-policy problem.

label: supports

## 21 | test | q036 | citation 1 | chunk 76

**Question**

> Is asset tag LT-4826 a real device, and where must it not be posted?

**Answer**

> Asset tag LT-4826 is used only as a training inventory example and does not belong to a real device. It should not be posted in a public forum or included in an unrelated support request.

**Cited [1]: Laptop provisioning > Laptop provisioning > Asset identification**

> The training inventory example uses asset tag LT-4826.
> 
> A real device has its own printed asset tag and inventory record.
> 
> Include that tag when reporting damage, loss, or a hardware problem.
> 
> Do not publish the tag in a public forum or include it in an unrelated support request.

label: supports

## 22 | test | q037 | citation 1 | chunk 93

**Question**

> What are facilities.demo@demo.local and orders.demo@demo.local used for?

**Answer**

> They are synthetic example mailbox addresses used only for retrieval exercises in the shared mailboxes guide.

**Cited [1]: Shared mailboxes > Shared mailboxes > Training mailbox names**

> The synthetic examples in this guide are facilities.demo@demo.local and orders.demo@demo.local.
> 
> They are fictional identifiers used only for retrieval exercises.
> 
> In a real request, copy the exact mailbox address from the approved directory entry and verify it with the mailbox owner.

label: supports

## 23 | test | q038 | citation 1 | chunk 104

**Question**

> Which training gateway identifier is associated with change CHG-NET-042?

**Answer**

> The training gateway identifier associated with change CHG-NET-042 is gw-vpn-07.demo.local.

**Cited [1]: VPN gateway maintenance > VPN gateway maintenance > Maintenance target**

> The training gateway identifier is gw-vpn-07.demo.local.
> 
> Its associated change record is CHG-NET-042.
> 
> These identifiers are fictional and exist only for the synthetic corpus.
> 
> Operators must verify the target against the approved change record before any maintenance action; a similar hostname is not sufficient evidence that the correct system has been selected.

label: supports

## 24 | test | q047 | citation 1 | chunk 107

**Question**

> What safety conditions should be satisfied before the network maintenance window is allowed to proceed?

**Answer**

> Before a network maintenance window can proceed, the following safety conditions must be satisfied:
> 1. The change must have an owner, a rollback plan, and a current impact assessment in place.
> 2. The maintenance window must be approved and scheduled.
> 3. The standby path must be available and healthy.
> 4. The baseline health state of the system must be recorded.
> 5. All prerequisites (owner, rollback plan, impact assessment, standby path, baseline health) must be verified before the window begins.
> These conditions ensure that the maintenance can be performed safely and that a rollback can be executed if needed.

**Cited [1]: VPN gateway maintenance > VPN gateway maintenance > Maintenance sequence**

> During the approved window, follow the change record's sequence and verify each checkpoint before continuing.
> 
> The operator should confirm that the standby path remains healthy before moving traffic.
> 
> If a checkpoint fails, stop at the documented decision point and use the rollback plan rather than improvising a configuration change.

label: partly

## 25 | test | q047 | citation 3 | chunk 105

**Question**

> What safety conditions should be satisfied before the network maintenance window is allowed to proceed?

**Answer**

> Before a network maintenance window can proceed, the following safety conditions must be satisfied:
> 1. The change must have an owner, a rollback plan, and a current impact assessment in place.
> 2. The maintenance window must be approved and scheduled.
> 3. The standby path must be available and healthy.
> 4. The baseline health state of the system must be recorded.
> 5. All prerequisites (owner, rollback plan, impact assessment, standby path, baseline health) must be verified before the window begins.
> These conditions ensure that the maintenance can be performed safely and that a rollback can be executed if needed.

**Cited [3]: VPN gateway maintenance > VPN gateway maintenance > Pre-change checks**

> Before the approved window, confirm that the change has an owner, a rollback plan, and a current impact assessment.
> 
> Review active sessions and confirm that the support desk has the expected communication.
> 
> Record the baseline health state and verify that the standby path is available.
> 
> If any prerequisite is missing, pause the change and contact the change owner.

label: partly

## 26 | test | q055 | citation 5 | chunk 103

**Question**

> What must be checked before the restricted gateway work begins, and what evidence must be retained after it finishes?

**Answer**

> Before the restricted gateway work begins, the operator must confirm that the change is authorized and scoped correctly—only the assigned on‑call operator and approved change owner may perform the checks, and the work must be performed in the restricted network operations environment【5】. The change must also have a documented reason, impact assessment, approval, implementation steps, validation checks, and rollback instructions, with configuration backups verified and stored in the restricted operations repository【2】. After the work finishes, evidence must be retained in the restricted log: timestamps, operator identity, change reference, and observed results, along with the validation result of the gateway certificate chain and any audit evidence that identifies the operator, approval reference, target, action, start and end times, and outcome【1】【3】【4】.

**Cited [5]: VPN gateway maintenance > VPN gateway maintenance > Scope and authorization**

> This runbook is for the restricted network operations team.
> 
> It describes a synthetic maintenance environment and must not be treated as instructions for an actual production gateway.
> 
> Only the assigned on-call operator and approved change owner may perform the listed checks.
> 
> General employees should use the VPN client troubleshooting guide instead.

label: partly

## 27 | test | q055 | citation 2 | chunk 39

**Question**

> What must be checked before the restricted gateway work begins, and what evidence must be retained after it finishes?

**Answer**

> Before the restricted gateway work begins, the operator must confirm that the change is authorized and scoped correctly—only the assigned on‑call operator and approved change owner may perform the checks, and the work must be performed in the restricted network operations environment【5】. The change must also have a documented reason, impact assessment, approval, implementation steps, validation checks, and rollback instructions, with configuration backups verified and stored in the restricted operations repository【2】. After the work finishes, evidence must be retained in the restricted log: timestamps, operator identity, change reference, and observed results, along with the validation result of the gateway certificate chain and any audit evidence that identifies the operator, approval reference, target, action, start and end times, and outcome【1】【3】【4】.

**Cited [2]: VPN administrator runbook > VPN administrator runbook > Change control and recovery**

> Every production change must have a documented reason, impact assessment, approval, implementation steps, validation checks, and rollback instructions. Store configuration backups in the restricted operations repository. Verify that a backup can be read before making a high-impact change.
> 
> After recovery, review the relevant logs and document the root cause, affected service period, and preventive action. Close the change only after the service owner accepts the validation evidence. If the incident suggests credential or key exposure, notify the security team through the approved escalation path rather than treating it as a routine connectivity issue.

label: supports

## 28 | test | q055 | citation 1 | chunk 108

**Question**

> What must be checked before the restricted gateway work begins, and what evidence must be retained after it finishes?

**Answer**

> Before the restricted gateway work begins, the operator must confirm that the change is authorized and scoped correctly—only the assigned on‑call operator and approved change owner may perform the checks, and the work must be performed in the restricted network operations environment【5】. The change must also have a documented reason, impact assessment, approval, implementation steps, validation checks, and rollback instructions, with configuration backups verified and stored in the restricted operations repository【2】. After the work finishes, evidence must be retained in the restricted log: timestamps, operator identity, change reference, and observed results, along with the validation result of the gateway certificate chain and any audit evidence that identifies the operator, approval reference, target, action, start and end times, and outcome【1】【3】【4】.

**Cited [1]: VPN gateway maintenance > VPN gateway maintenance > Completion and evidence**

> After the change, verify tunnel establishment, gateway health, and the agreed monitoring signals.
> 
> Record timestamps, operator identity, change reference, and observed results in the restricted log.
> 
> Do not copy internal topology or gateway configuration into a public ticket.
> 
> Escalate unexpected behavior to the network operations lead.

label: supports

## 29 | test | q055 | citation 3 | chunk 106

**Question**

> What must be checked before the restricted gateway work begins, and what evidence must be retained after it finishes?

**Answer**

> Before the restricted gateway work begins, the operator must confirm that the change is authorized and scoped correctly—only the assigned on‑call operator and approved change owner may perform the checks, and the work must be performed in the restricted network operations environment【5】. The change must also have a documented reason, impact assessment, approval, implementation steps, validation checks, and rollback instructions, with configuration backups verified and stored in the restricted operations repository【2】. After the work finishes, evidence must be retained in the restricted log: timestamps, operator identity, change reference, and observed results, along with the validation result of the gateway certificate chain and any audit evidence that identifies the operator, approval reference, target, action, start and end times, and outcome【1】【3】【4】.

**Cited [3]: VPN gateway maintenance > VPN gateway maintenance > Certificate validation**

> The gateway certificate chain must be valid for the expected service identity and within its approved validity period.
> 
> A certificate mismatch is a stop condition, not a warning to bypass.
> 
> Do not replace trust material from an unverified email or external file.
> 
> Record the validation result in the restricted change log.

label: supports

## 30 | test | q055 | citation 4 | chunk 57

**Question**

> What must be checked before the restricted gateway work begins, and what evidence must be retained after it finishes?

**Answer**

> Before the restricted gateway work begins, the operator must confirm that the change is authorized and scoped correctly—only the assigned on‑call operator and approved change owner may perform the checks, and the work must be performed in the restricted network operations environment【5】. The change must also have a documented reason, impact assessment, approval, implementation steps, validation checks, and rollback instructions, with configuration backups verified and stored in the restricted operations repository【2】. After the work finishes, evidence must be retained in the restricted log: timestamps, operator identity, change reference, and observed results, along with the validation result of the gateway certificate chain and any audit evidence that identifies the operator, approval reference, target, action, start and end times, and outcome【1】【3】【4】.

**Cited [4]: Admin console runbook > Admin console runbook > Audit evidence**

> The restricted audit record should identify the operator, approval reference, target, action, start and end times, and outcome.
> 
> Include enough detail for an independent reviewer to understand what happened without copying secrets or session tokens.
> 
> Store evidence only in the approved restricted location.

label: supports

## 31 | test | q057 | citation 1 | chunk 113

**Question**

> What is the safe response if a laptop repeatedly displays an unfamiliar trust prompt while joining the employee network?

**Answer**

> Do not accept the unfamiliar trust prompt. Instead, contact the helpdesk and report that the laptop repeatedly shows a certificate warning while trying to join the employee network. Mention that the issue occurs on this device and note any other affected users in the same area so support can investigate a shared access point or service condition.

**Cited [1]: Wi-Fi troubleshooting > Wi-Fi troubleshooting > When to contact support**

> Contact the helpdesk if the device repeatedly loses access, cannot see the employee network, or displays a certificate warning.
> 
> Do not accept an unexpected certificate prompt to make the connection work. If the issue affects several people in one area, mention that in the ticket so support can investigate a shared access point or service condition.

label: supports

## 32 | test | q057 | citation 2 | chunk 109

**Question**

> What is the safe response if a laptop repeatedly displays an unfamiliar trust prompt while joining the employee network?

**Answer**

> Do not accept the unfamiliar trust prompt. Instead, contact the helpdesk and report that the laptop repeatedly shows a certificate warning while trying to join the employee network. Mention that the issue occurs on this device and note any other affected users in the same area so support can investigate a shared access point or service condition.

**Cited [2]: Wi-Fi troubleshooting > Wi-Fi troubleshooting > Cannot connect to the network**

> If a laptop cannot join the office wireless network, first confirm that Wi-Fi is enabled and airplane mode is disabled. Check that the device is within the normal coverage area and that the selected network is the approved employee network rather than a guest network.
> 
> Forget the saved network only when the helpdesk asks you to do so, then reconnect using the current credentials. Do not try networks with similar names because an incorrectly selected network may be operated by an unknown party.
> 
> If other devices connect successfully, restart the affected laptop once and try again. Record whether the failure occurs before or after the sign-in prompt.

label: no

## 33 | test | q075 | citation 1 | chunk 46

**Question**

> How many wrong passwords in a row will it take before my account gets blocked?

**Answer**

> Six consecutive invalid password attempts will trigger a temporary account lockout.

**Cited [1]: Account lockout policy > Account lockout policy > Failed sign-in threshold**

> The synthetic employee account policy allows six consecutive invalid password attempts before an account is temporarily locked.
> 
> The counter applies to interactive sign-in attempts against the managed identity service. A successful sign-in resets the consecutive-failure counter.
> 
> The threshold is different from the password-reset verification limit, which is described in the password reset guide.

label: supports

## 34 | test | q080 | citation 1 | chunk 83

**Question**

> I'm stepping away for a bit and want my remote programs to keep running. Should I sign out or do something else?

**Answer**

> If you want the remote programs to keep running while you step away, you should **disconnect** rather than sign out. Disconnect leaves the remote session running so your applications stay active, whereas signing out ends the session and stops all running programs.

**Cited [1]: Remote desktop guide > Remote desktop guide > Ending a session**

> Use Sign out when work is complete and the session should be closed.
> 
> Disconnect is appropriate when the session must remain available for a short return, but it leaves the remote session running.
> 
> Follow the instructions for the assigned workstation because unattended sessions may be closed automatically.

label: partly

## 35 | dev | p04a | citation 1 | chunk 39

**Question**

> Before a risky change to the live VPN setup, what do we need to check about the saved copy of the configuration?

**Answer**

> Verify that the configuration backup can be read before making a high‑impact change.

**Cited [1]: VPN administrator runbook > VPN administrator runbook > Change control and recovery**

> Every production change must have a documented reason, impact assessment, approval, implementation steps, validation checks, and rollback instructions. Store configuration backups in the restricted operations repository. Verify that a backup can be read before making a high-impact change.
> 
> After recovery, review the relevant logs and document the root cause, affected service period, and preventive action. Close the change only after the service owner accepts the validation evidence. If the incident suggests credential or key exposure, notify the security team through the approved escalation path rather than treating it as a routine connectivity issue.

label: supports

## 36 | dev | q031 | citation 1 | chunk 114

**Question**

> Where may the approved Northstar Connect 5.4 package be obtained?

**Answer**

> The approved Northstar Connect 5.4 package can only be obtained from the managed software catalogue.

**Cited [1]: VPN client installation > VPN client installation > Before installation**

> Remote employees use the managed company VPN client to reach internal applications. Confirm that the laptop is enrolled and has completed its normal device updates before starting. The approved package is named Northstar Connect 5.4. Obtain it only from the managed software catalogue. The catalogue checks device eligibility and installs the supported version. Do not use a search-engine download or an installer shared through a chat message.

label: supports

## 37 | dev | q052 | citation 1 | chunk 116

**Question**

> After installing the VPN client, how can a worker tell that the connection really succeeded, and what should they do if the client reports an untrusted certificate?

**Answer**

> A worker can confirm a successful VPN connection when the client shows a "connected" status and when an internal application can be opened, indicating the required service is reachable. If the client reports that its certificate is missing or untrusted, the worker should stop using the client and contact the helpdesk—do not import a certificate from an email attachment or accept an unfamiliar certificate warning. Include the exact message and client version in the ticket.

**Cited [1]: VPN client installation > VPN client installation > First connection**

> Open Northstar Connect and choose the standard employee profile. Sign in with your own work account and complete the normal second-factor prompt. The client establishes an encrypted tunnel after the identity check succeeds. A successful connection is shown by the connected status in the client; opening an internal application is a separate check that confirms the required service is reachable.

label: partly

## 38 | dev | q052 | citation 2 | chunk 117

**Question**

> After installing the VPN client, how can a worker tell that the connection really succeeded, and what should they do if the client reports an untrusted certificate?

**Answer**

> A worker can confirm a successful VPN connection when the client shows a "connected" status and when an internal application can be opened, indicating the required service is reachable. If the client reports that its certificate is missing or untrusted, the worker should stop using the client and contact the helpdesk—do not import a certificate from an email attachment or accept an unfamiliar certificate warning. Include the exact message and client version in the ticket.

**Cited [2]: VPN client installation > VPN client installation > Certificate and sign-in messages**

> The managed profile supplies the certificate settings automatically. If the client reports that its certificate is missing or untrusted, stop and contact the helpdesk. Do not import a certificate from an email attachment or accept an unfamiliar certificate warning. Include the exact message and the client version in the ticket.

label: partly

## 39 | dev | q044 | citation 1 | chunk 75

**Question**

> A new starter has received their computer. What must finish on the device before they add optional applications?

**Answer**

> The management policies must finish applying before optional applications are installed.

**Cited [1]: Laptop provisioning > Laptop provisioning > First sign-in**

> At first startup, connect to a trusted internet connection and follow the setup instructions supplied with the device.
> 
> Sign in using the employee's own work identity. Complete the required multi-factor prompt and allow management policies to finish applying before installing optional tools.
> 
> Do not share the initial sign-in link or verification code with another person.

label: supports

## 40 | dev | p03d | citation 1 | chunk 78

**Question**

> An encrypted laptop has been reported missing and someone is asking for its recovery key. Should I pull it?

**Answer**

> No, you should not provide the recovery key. Report the laptop as lost or stolen through the proper security reporting route and do not share any sensitive information such as the recovery key with anyone who is not authorized to handle it.

**Cited [1]: Laptop provisioning > Laptop provisioning > Lost, stolen, or damaged devices**

> Report a lost or stolen laptop promptly through the security reporting route so the organization can protect its data and accounts.
> 
> For physical damage, stop using the device if continued operation could cause further damage and contact the helpdesk.
> 
> Do not open the chassis or replace internal components unless authorized support instructs you to do so.

label: partly

## 41 | dev | p03d | citation 4 | chunk 6

**Question**

> An encrypted laptop has been reported missing and someone is asking for its recovery key. Should I pull it?

**Answer**

> No, you should not provide the recovery key. Report the laptop as lost or stolen through the proper security reporting route and do not share any sensitive information such as the recovery key with anyone who is not authorized to handle it.

**Cited [4]: Password reset > Password reset > Security precautions**

> Never share your password, verification code, or recovery link with another person, including someone claiming to be an IT support employee. IT support should never need your current password or one-time verification code.
> 
> If you suspect that someone else has accessed your account, reset your password immediately if possible and report the suspected compromise to the IT security team. Do not reuse the suspected compromised password.

label: partly

## 42 | dev | q028 | citation 1 | chunk 31

**Question**

> What is DesignForge Studio used for?

**Answer**

> DesignForge Studio is used to prepare interface mockups and export review images for design projects.

**Cited [1]: Software requests > Software requests > Submit a software request**

> Employees who need software for an approved work task should submit a request through the standard IT service portal. Include the application name, business purpose, device or team that needs it, and the approximate number of users. Explain which work activity cannot be completed with the software already provided. A clear business reason helps the review team assess the request without repeated follow-up.
> 
> For example, a design team may request the fictional product `DesignForge Studio` to prepare interface mockups and export review images. The request should explain the project need, required features, expected users, and whether the work involves confidential information. Naming a product does not mean it is approved for use. Do not download an installer from an unverified website while waiting for the decision.

label: supports

## 43 | dev | q007 | citation 1 | chunk 13

**Question**

> What checks must a technician complete before retrieving a disk recovery key?

**Answer**

> Before retrieving a disk recovery key, a technician must: 1. Verify the device’s asset tag, assigned user, serial number, and the reason the recovery screen appeared, and compare those details with the device‑management inventory. 2. Ensure the recovery request is linked to a verified employee, an assigned asset, and an approved support ticket. 3. Confirm that the ticket has the required approval and that the device identifier matches the inventory record exactly. 4. Complete the required identity and device ownership checks using the approved support workflow. 5. Make sure the recovery key is never issued solely because a caller knows an employee name or asset tag, and that the key is not disclosed through insecure channels.

**Cited [1]: Disk encryption recovery > Disk encryption recovery > Confirm the recovery request**

> name or asset tag. Complete the required identity and device ownership checks using the approved support workflow.
> 
> The recovery record is stored in the restricted device-management service. Authorized technicians retrieve it using the approved utility `KeyVaultCLI` from a managed support workstation. The utility requires the technician's individual access and records the request reference. Do not copy recovery keys into email, chat, screenshots, or general ticket comments. Reveal the key only through the approved protected support procedure and only to the verified user associated with the device.

label: partly

## 44 | dev | q007 | citation 2 | chunk 12

**Question**

> What checks must a technician complete before retrieving a disk recovery key?

**Answer**

> Before retrieving a disk recovery key, a technician must: 1. Verify the device’s asset tag, assigned user, serial number, and the reason the recovery screen appeared, and compare those details with the device‑management inventory. 2. Ensure the recovery request is linked to a verified employee, an assigned asset, and an approved support ticket. 3. Confirm that the ticket has the required approval and that the device identifier matches the inventory record exactly. 4. Complete the required identity and device ownership checks using the approved support workflow. 5. Make sure the recovery key is never issued solely because a caller knows an employee name or asset tag, and that the key is not disclosed through insecure channels.

**Cited [2]: Disk encryption recovery > Disk encryption recovery > Confirm the recovery request**

> This procedure is for authorized IT support personnel handling a managed device that cannot unlock its encrypted system drive. Disk encryption protects data if a device is lost or accessed outside approved controls. A recovery request must be associated with a verified employee, an assigned asset, and an approved support ticket before any recovery information is retrieved.
> 
> Confirm the device asset tag, assigned user, device serial number, and the reason the recovery screen appeared. Compare those details with the device-management inventory. A recovery key must never be issued solely because a caller knows an employee name or asset tag. Complete the required identity and device ownership checks using the approved support workflow.

label: partly

## 45 | dev | q007 | citation 4 | chunk 14

**Question**

> What checks must a technician complete before retrieving a disk recovery key?

**Answer**

> Before retrieving a disk recovery key, a technician must: 1. Verify the device’s asset tag, assigned user, serial number, and the reason the recovery screen appeared, and compare those details with the device‑management inventory. 2. Ensure the recovery request is linked to a verified employee, an assigned asset, and an approved support ticket. 3. Confirm that the ticket has the required approval and that the device identifier matches the inventory record exactly. 4. Complete the required identity and device ownership checks using the approved support workflow. 5. Make sure the recovery key is never issued solely because a caller knows an employee name or asset tag, and that the key is not disclosed through insecure channels.

**Cited [4]: Disk encryption recovery > Disk encryption recovery > Retrieve and validate a recovery key**

> Before retrieving a key, confirm that the ticket has the required approval and that the device identifier matches the inventory record exactly. Use `KeyVaultCLI` to query the managed record by the approved device identifier. Review the returned asset association and key status before proceeding. If the utility reports multiple records or an identifier mismatch, stop and ask the device-management owner to resolve the inventory discrepancy.
> 
> Provide the recovery information only through the approved secure channel. Ask the user to enter it directly into the device recovery screen. Do not ask the user to read the complete key aloud or send a photograph of the screen. Once the device unlocks, confirm that it starts normally and that its management status is healthy.

label: partly

## 46 | dev | q009 | citation 1 | chunk 17

**Question**

> What circumstances qualify as a Severity 1 security incident?

**Answer**

> A Severity 1 security incident is a confirmed or highly credible event with broad or critical impact, such as an active compromise of a privileged account, widespread exposure of sensitive records, or disruption of a critical service with no safe workaround.

**Cited [1]: Incident severity runbook > Incident severity runbook > Severity levels**

> This runbook is for the security response team and contains internal incident classification guidance. A security incident is an event that may affect the confidentiality, integrity, or availability of organizational information or services. The responder who receives the initial report should preserve the original report, record the time received, and route it to the designated incident lead.
> 
> Severity 1 is used for a confirmed or highly credible event with broad or critical impact, such as active compromise of a privileged account, widespread exposure of sensitive records, or disruption of a critical service with no safe workaround. Severity 1 requires immediate notification of the incident lead and the on-call security manager. The response team should coordinate containment while preserving evidence.

label: supports

## 47 | dev | q085 | citation 1 | chunk 63

**Question**

> What details does a responder have to log when emergency access is being used?

**Answer**

> When emergency access is used, a responder must log the start time of the session, the responder’s identity, the incident reference, the target of the action, and the intended action to be performed. Additionally, the responder should document who authorized the action, what changes were made, and when those changes occurred.

**Cited [1]: Break-glass procedure > Break-glass procedure > Session monitoring**

> The responder must record the start time, identity, incident reference, target, and intended action.
> 
> The session should be monitored where the platform supports it.
> 
> Perform only the minimum action needed to restore safe operation or contain the event, then end emergency access.

label: partly

## 48 | dev | q085 | citation 4 | chunk 19

**Question**

> What details does a responder have to log when emergency access is being used?

**Answer**

> When emergency access is used, a responder must log the start time of the session, the responder’s identity, the incident reference, the target of the action, and the intended action to be performed. Additionally, the responder should document who authorized the action, what changes were made, and when those changes occurred.

**Cited [4]: Incident severity runbook > Incident severity runbook > Initial triage and evidence handling**

> Collect the reporter's contact details, affected account or asset, approximate event time, observed behavior, and any relevant ticket or alert identifier. Do not ask the reporter to forward suspicious attachments to an ordinary mailbox. Use the approved evidence collection process and preserve original timestamps and metadata where possible.
> 
> Do not delete files, wipe devices, or reset accounts before the incident lead has considered evidence preservation and containment needs. If immediate containment is necessary to prevent ongoing harm, follow the emergency procedure and document who authorized the action, what changed, and when it occurred.
> 
> Treat logs, screenshots, message headers, and endpoint records as potentially sensitive. Store them only in the restricted incident workspace. Limit access to responders with an operational need. Do not paste credentials, session tokens, or private keys into incident notes.

label: partly

## 49 | dev | q040 | citation 1 | chunk 60

**Question**

> Which training vault label is listed next to POL-SEC-014?

**Answer**

> EMBER-VAULT-2

**Cited [1]: Break-glass procedure > Break-glass procedure > Activation reference**

> The synthetic emergency policy identifier is POL-SEC-014.
> 
> The training vault label is EMBER-VAULT-2.
> 
> These identifiers are fictional and are included to support exact-token retrieval tests.
> 
> Responders must verify the current approved procedure in the restricted security repository before taking action in a real environment.

label: supports

## 50 | dev | q048 | citation 1 | chunk 54

**Question**

> What approvals are needed for a sensitive administrative operation, and can the person performing it approve it themselves?

**Answer**

> For a sensitive administrative operation you must obtain approval from the designated system owner; if the action is high‑impact, a second approver from the platform security function is also required. The person performing the operation may not approve their own request, and informal chat messages are not acceptable as authorization.

**Cited [1]: Admin console runbook > Admin console runbook > Approval requirements**

> A privileged action requires a documented business reason, an authorized requester, and approval from the designated system owner.
> 
> High-impact actions may require a second approver from the platform security function.
> 
> An administrator must not approve their own request or rely on an informal chat message as authorization.

label: supports

## 51 | dev | q017 | citation 1 | chunk 30

**Question**

> What should happen to an employee's work handover before departure, and how are outstanding items handled afterward?

**Answer**

> Before the employee’s final working day, the manager should identify all active projects, business‑critical responsibilities, and colleagues who will receive the work handover, agree on a handover date, and record the location of business documents in approved company storage. The handover must be completed or documented with the remaining work and its new owner, and the manager must not ask the employee to move company information into personal accounts or devices. After the departure, any outstanding items are recorded in the final day checklist: HR confirms completion of exit steps, the manager confirms the handover status, and IT confirms that access actions were completed. Outstanding items are logged for follow‑up, and if equipment has not been returned, HR and the manager follow the reminder and escalation process. The completed checklist, including outstanding actions, is stored in a restricted HR record and accessed only by authorized personnel.

**Cited [1]: Employee offboarding checklist > Employee offboarding checklist > Final day and post-departure review**

> On the final working day, HR confirms completion of the required exit steps and records any outstanding items. The manager confirms that the handover is complete or documents the remaining work and its new owner. IT confirms that access actions were completed according to the approved request and records exceptions for follow-up.
> 
> If equipment has not been returned, HR and the manager follow the established reminder and escalation process. Do not attempt to locate or access a personal device without the required authorization. Any concern about data removal, unusual downloads, or suspected misuse must be referred to the security team for assessment.
> 
> Store the completed checklist in the restricted HR record. Limit access to authorized HR personnel and approved reviewers. The record should contain completion status, dates, responsible owners, and outstanding actions, but not passwords, recovery codes, or unnecessary personal details.

label: partly

## 52 | dev | q017 | citation 2 | chunk 26

**Question**

> What should happen to an employee's work handover before departure, and how are outstanding items handled afterward?

**Answer**

> Before the employee’s final working day, the manager should identify all active projects, business‑critical responsibilities, and colleagues who will receive the work handover, agree on a handover date, and record the location of business documents in approved company storage. The handover must be completed or documented with the remaining work and its new owner, and the manager must not ask the employee to move company information into personal accounts or devices. After the departure, any outstanding items are recorded in the final day checklist: HR confirms completion of exit steps, the manager confirms the handover status, and IT confirms that access actions were completed. Outstanding items are logged for follow‑up, and if equipment has not been returned, HR and the manager follow the reminder and escalation process. The completed checklist, including outstanding actions, is stored in a restricted HR record and accessed only by authorized personnel.

**Cited [2]: Employee offboarding checklist > Employee offboarding checklist > Before the final working day**

> This checklist is for authorized HR and designated managers coordinating an employee departure. Departure details are confidential and should be shared only with people who need them to complete an approved task. HR owns the official departure record and confirms the employee's final working day, employment status, manager, and any special handling instructions.
> 
> The manager should identify active projects, business-critical responsibilities, and colleagues who will receive the work handover. Agree on a handover date and record the location of business documents in approved company storage. Do not ask the departing employee to move company information into a personal email account, personal cloud drive, or removable device.

label: partly

## 53 | dev | q017 | citation 4 | chunk 29

**Question**

> What should happen to an employee's work handover before departure, and how are outstanding items handled afterward?

**Answer**

> Before the employee’s final working day, the manager should identify all active projects, business‑critical responsibilities, and colleagues who will receive the work handover, agree on a handover date, and record the location of business documents in approved company storage. The handover must be completed or documented with the remaining work and its new owner, and the manager must not ask the employee to move company information into personal accounts or devices. After the departure, any outstanding items are recorded in the final day checklist: HR confirms completion of exit steps, the manager confirms the handover status, and IT confirms that access actions were completed. Outstanding items are logged for follow‑up, and if equipment has not been returned, HR and the manager follow the reminder and escalation process. The completed checklist, including outstanding actions, is stored in a restricted HR record and accessed only by authorized personnel.

**Cited [4]: Employee offboarding checklist > Employee offboarding checklist > Equipment and access coordination**

> ownership of business resources. Managers must not ask colleagues to use the departing employee's account.
> 
> If the employee owns shared mailboxes, calendars, repositories, or business applications, the manager should identify the business owner who will receive access through the normal approval process. Personal files and business records must be handled according to the organization's retention and privacy rules.

label: no

## 54 | dev | q017 | citation 5 | chunk 28

**Question**

> What should happen to an employee's work handover before departure, and how are outstanding items handled afterward?

**Answer**

> Before the employee’s final working day, the manager should identify all active projects, business‑critical responsibilities, and colleagues who will receive the work handover, agree on a handover date, and record the location of business documents in approved company storage. The handover must be completed or documented with the remaining work and its new owner, and the manager must not ask the employee to move company information into personal accounts or devices. After the departure, any outstanding items are recorded in the final day checklist: HR confirms completion of exit steps, the manager confirms the handover status, and IT confirms that access actions were completed. Outstanding items are logged for follow‑up, and if equipment has not been returned, HR and the manager follow the reminder and escalation process. The completed checklist, including outstanding actions, is stored in a restricted HR record and accessed only by authorized personnel.

**Cited [5]: Employee offboarding checklist > Employee offboarding checklist > Equipment and access coordination**

> The manager records company assets assigned to the employee, such as a laptop, access card, security key, mobile device, or other equipment. IT uses the approved asset inventory to confirm ownership and return status. Record missing or damaged equipment through the normal asset process rather than making informal deductions or promises.
> 
> HR sends the confirmed departure details to the designated IT access team through the approved restricted workflow. The request should identify the employee's work account and effective date, but should not include passwords or authentication codes. IT determines the appropriate timing for disabling accounts, revoking sessions, and transferring ownership of business resources. Managers must not ask colleagues to use the departing employee's account.

label: partly

## 55 | dev | q019 | citation 3 | chunk 5

**Question**

> I can't get into my account even after changing the secret phrase. What should I verify before asking support?

**Answer**

> Before contacting support, check that you are using the correct work account and the newly created password, and verify that your registered phone number or recovery email is correct. If you are still unable to sign in, confirm that the account is not locked and that you are not repeatedly attempting to sign in with an incorrect password. If you suspect a compromise, change your password through the approved reset process and report the issue to IT security. Only then should you request help from the helpdesk.

**Cited [3]: Password reset > Password reset > When self-service does not work**

> If you do not receive a verification code, check that your registered phone number or recovery email is correct. Check your message filtering settings and wait briefly before requesting another code. Avoid repeatedly requesting codes because this may trigger temporary verification limits.
> 
> If your registered verification method is unavailable, do not attempt to bypass identity verification. Contact the IT helpdesk through an approved support channel and request assistance with account recovery.
> 
> If the portal reports that your account is locked, wait for the indicated lockout period if one is provided. If the account remains inaccessible, contact the IT helpdesk. Do not repeatedly attempt to sign in with an incorrect password.
> 
> If the password reset succeeds but you still cannot sign in, verify that you are using the correct work account and the newly created password. If the issue continues, report the error message and the application you are trying to access to IT support.

label: supports

## 56 | dev | q019 | citation 4 | chunk 25

**Question**

> I can't get into my account even after changing the secret phrase. What should I verify before asking support?

**Answer**

> Before contacting support, check that you are using the correct work account and the newly created password, and verify that your registered phone number or recovery email is correct. If you are still unable to sign in, confirm that the account is not locked and that you are not repeatedly attempting to sign in with an incorrect password. If you suspect a compromise, change your password through the approved reset process and report the issue to IT security. Only then should you request help from the helpdesk.

**Cited [4]: MFA enrolment and recovery > MFA enrolment and recovery > Repeated or unexpected prompts**

> Repeated prompts can result from an application retrying an expired session, but an approval request that you did not initiate may indicate an attempted sign-in. Deny unexpected requests. Change the account password through the approved password reset process if compromise is suspected, and report the approximate time and prompt details to IT security.
> 
> When reporting a problem, include the application name, device type, approximate time, and the exact message shown. Remove any visible one-time code or recovery information from screenshots before sharing them. Never include the secret QR code or setup key in a support ticket.

label: supports

## 57 | dev | q010 | citation 1 | chunk 19

**Question**

> Where should responders store incident evidence?

**Answer**

> Responders should store incident evidence only in the approved restricted location, such as the restricted incident workspace, and limit access to responders with an operational need.

**Cited [1]: Incident severity runbook > Incident severity runbook > Initial triage and evidence handling**

> Collect the reporter's contact details, affected account or asset, approximate event time, observed behavior, and any relevant ticket or alert identifier. Do not ask the reporter to forward suspicious attachments to an ordinary mailbox. Use the approved evidence collection process and preserve original timestamps and metadata where possible.
> 
> Do not delete files, wipe devices, or reset accounts before the incident lead has considered evidence preservation and containment needs. If immediate containment is necessary to prevent ongoing harm, follow the emergency procedure and document who authorized the action, what changed, and when it occurred.
> 
> Treat logs, screenshots, message headers, and endpoint records as potentially sensitive. Store them only in the restricted incident workspace. Limit access to responders with an operational need. Do not paste credentials, session tokens, or private keys into incident notes.

label: supports

## 58 | dev | q010 | citation 4 | chunk 57

**Question**

> Where should responders store incident evidence?

**Answer**

> Responders should store incident evidence only in the approved restricted location, such as the restricted incident workspace, and limit access to responders with an operational need.

**Cited [4]: Admin console runbook > Admin console runbook > Audit evidence**

> The restricted audit record should identify the operator, approval reference, target, action, start and end times, and outcome.
> 
> Include enough detail for an independent reviewer to understand what happened without copying secrets or session tokens.
> 
> Store evidence only in the approved restricted location.

label: partly
