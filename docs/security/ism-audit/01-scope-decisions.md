# Scope decisions and the owner's answers

Audit of TheForge against the ISM controls workbook (System security plan annex template, September 2026 release; 1,143 controls, 49 principles).
Read from the TheForge repository at commit `63b04d3` on 2026-12-04.
The owner's answers to the ten scope questions are applied throughout.

## The boundary I assessed

The owner's scoping: the audit is about creating and maintaining high-quality software, and tests whether a well-instructed team of AI agents, inside a suitable lifecycle framework and supervised by one competent human who does not read the source code, can meet the ISM for software development and maintenance.

So the system being assessed is a development and maintenance capability, not a deployed product:

- the lifecycle rules, skills, guards and evidence the Forge ships (`template/`);
- the agents that follow them, and the single human who supervises;
- the development system they work in: the repository, the tracker, the build and test pipeline, the agent harness and its credentials;
- the security properties that process must build into whatever software it delivers.

A control is in scope when the development and maintenance team produces or performs it: as code, as configuration held in the repository, as a document, as a process step, or as evidence.
A control is out of scope when an operating organisation's enterprise IT delivers it and no artefact of the software team is involved (workstations, networks, buildings, telephones, media, personnel vetting of staff other than the supervisor).

**The single human is the operator-developer, not the organisation** (owner decision Q1). The Forge's one-human framing describes the person in charge of using the Forge to create the software and supervising its agents. That person works inside a larger organisation, and the organisation's own controls are a precondition the Forge's product inherits, not something the operator-developer stands in for.

Result: **326 controls in the control table; 22 provisioned by or inherited into the consuming project; 795 out** (112 because they apply only above OFFICIAL: Sensitive, 683 for the reasons in the tables below, including those inherited from the organisation).

## Inherited from the organisation (owner decision Q1)

The product of using the Forge satisfies the ISM only if it can inherit all of the following from the organisation the operator-developer works within. They are not rated here; each is a dependency the project must be able to show it inherits:

- the board and executive committee controls (10): ISM-1997 to ISM-2006;
- the chief information security officer controls (18): ISM-0714, 1478, 1617, 1966, 0724, 0725, 0726, 0718, 1918, 0733, 1618, 0734, 0720, 0731, 0732, 0717, 2020, 0735;
- personnel security beyond the operator-developer's own training: vetting, and personal conduct online (ISM-2071, 2126, 0820, 2104, 2105, 2106, 0824);
- emergency (break-glass) access arrangements (ISM-1610 to ISM-1615);
- enterprise IT: workstations, networks, gateways, email, physical security, cabling, equipment and media handling, and enterprise mobility, as the section table below sets out;
- at an OFFICIAL: Sensitive target, 11 further controls that apply only from that level: physical security (ISM-0810, 1053, 1530), emanation security (1884), enterprise mobility and privately owned devices (1400, 1866, 2095, 1482, 1867) and media destruction (0839, 0840).

The system's own documents also sit under organisation-level ones, such as the cyber security strategy (ISM-0039); that row stays in the table, rated against whether the project points at it.
The Forge should state this dependency explicitly in its template docs (`03-recommendations.md`, R14).

## Provisioned by or inherited into the consuming project (owner decision Q7)

The project that consumes the Forge decides for itself where to host its git repository (GitHub, GitLab or another), which agent models and agent harness to use, and which development environments to run. None of these is controlled by or supplied by the Forge: the project provisions them, or inherits them from its organisation, together with their assurance.
So the managed-service and cloud-service controls are not rated in the control table. The 22 that were in scope are listed here, to be answered in each consuming project's own annex:

| Topic | Controls |
|---|---|
| Managed service register | ISM-1736, 1737 |
| Assessment of managed service providers | ISM-1793 |
| Outsourced cloud service register | ISM-1637, 1638 |
| Assessment of outsourced cloud service providers | ISM-1570 |
| Contractual security requirements with service providers | ISM-1395, 0072, 1571, 1738, 1804, 0141, 1794, 1451, 1572, 1573, 1574, 1575 |
| Access to systems by service providers | ISM-1073, 2124, 1576, 2125 |

At an OFFICIAL: Sensitive target the provider assessments (ISM-1793, 1570) must be at that level, which may limit which models and hosts a project can use.
The same services also deliver parts of controls that stay in the table, chiefly the AI application controls applied to the agent team (Q9); there the Responsibility cell marks the provider's share '(inherited)'.
The Forge's part is to state this boundary in its template docs and give the project a supplier register and shared responsibility page to answer it with (`03-recommendations.md`, R14).

## Assumptions

1. **Classification target: non-classified through OFFICIAL: Sensitive** (owner decision Q5). Development with the Forge will often handle material up to and including OFFICIAL: Sensitive, and the software it creates could be used at any classification, so the development environment and process are rated against that range. The rows are not re-rated per level; the CSV's 'Classification applicability' column carries each row's NC, OS, P, S and TS flags, and where applicability changes it is flagged:
   - every one of the other 323 rows applies identically at non-classified, OFFICIAL: Sensitive and PROTECTED;
   - three controls apply only from OFFICIAL: Sensitive and are in the table, marked '(from OS)': ISM-2112 (AI applications handling such data have direct access to public data sources disabled), the most material, because the Forge sends agents to the open web for primary sources (`06-restricted-access-and-competency.md`); and ISM-0457 and 0465 (Common Criteria-evaluated cryptography for data at rest on media and in transit), which also bear on source sent to the code host and model provider;
   - 11 more apply only from OFFICIAL: Sensitive but belong to the organisation (see 'Inherited from the organisation'), and the provider assessments in the provisioned set must match the level;
   - 112 controls apply only above OFFICIAL: Sensitive and are out; a project targeting PROTECTED or higher needs its own re-cut;
   - three apply at non-classified only (ISM-1973 to 1975, physical) and are out as organisation controls at any level.
   The product's own target classification is the project owner's decision (`03-recommendations.md`, R21).
2. **Maturity target.** The ISM itself has no maturity levels; the workbook's ML1 to ML3 columns map 126 controls to the Essential Eight. Every in-scope control is rated regardless of that mapping, which is shown beside the identifier (`E8 ML123`). No single maturity level is assumed: the project owner records one with the target classification (R21).
3. **Responsibility has four holders, and two outside parties.** *Forge template*: what ships in `template/` and binds every consuming project. *Consuming project*: what the project's agents must decide or build under the Forge's process (stage 0 choices, the threat model's content, the product's own security features). *Owner*: the consuming project's owner, the operator-developer, who alone can accept risk, sign contracts, configure the hosting platform and report outside; not the organisation. *Platform or harness provider*: the code host, CI, agent harness and model provider, which the project provisions or inherits and the Forge neither controls nor supplies (Q7); marked '(inherited)' where it shares a control with the Forge (Q9). Outside the table: the organisation, whose controls are inherited (Q1).
4. **What earns a rating.** A rating is about what the Forge mandates and enforces in a consuming project. This staging repository doing something for itself does not count toward the rating; it is noted separately in each row. A rule with no guard and no evidence trail is Partial at most.
5. **'Not evidenced (inherited)'** is used where a provided service probably delivers the control (authentication, audit logs, MFA, harness permission settings) but the Forge neither requires the project to confirm it nor records proof. In workbook terms: Not Implemented, Inherited, Insufficient Evidence.
6. **Conditional controls** (web, mobile, AI application, database, cryptography) apply only if a consuming project builds that kind of thing. They are rated on whether the Forge would make an agent team meet them when they do apply, and are marked 'Conditional' so they can be filtered out. 91 of the 326 are conditional.
7. **The AI application controls are applied to the Forge's own agent team** (owner decision Q9), which is itself an agentic AI application, as well as to AI products a project might build. Each such row states a responsibility split: what is inherited from the harness and model provider (for example the harness's auto-approve behaviour), and what the Forge implements itself (its human-gating rules, such as owner approval of SDLC statement wording, `.forge/process-and-evidence.md`). Six rows whose whole substance is a harness or provider setting are rated 'Not evidenced (inherited)'.
8. **The training controls are rated against the consuming project's owner** (owner decision Q10). Completing them is the operator-developer's responsibility; the Forge does not assess the supervising human's competency. The models' competency is a separate evidence item (`06-restricted-access-and-competency.md`).

## How the first-pass candidate split came out

The mechanical first pass proposed 400 in scope (a), 266 borderline (b) and 477 out (c). After reading the controls and applying the owner's answers:

| Candidate bucket | In table | Provisioned or inherited by the project | Out: above OFFICIAL: Sensitive | Out: other |
|---|---|---|---|---|
| (a) 400 | 292 | 22 | 21 | 65 |
| (b) 266 | 34 | 0 | 19 | 213 |
| (c) 477 | 0 | 0 | 72 | 405 |
| Total 1,143 | 326 | 22 | 112 | 683 |

All (c) exclusions are confirmed. Their justification, as the workbook's Info sheet requires: cabling, emanation security, telephony, fax, multifunction devices, video conferencing, email infrastructure and usage, enterprise mobility, gateways, cross-domain solutions, IT equipment and media handling, wired and wireless network devices, physical security, directory-service hardening and end-user application hardening have no artefact that a software development and maintenance team produces. They belong to whoever runs the organisation's IT.

## Decisions on the borderline (b) candidates

An asterisk marks a control that is out because it applies only above OFFICIAL: Sensitive.

| Guideline / Section | Topics | In | Out | Rationale for anything left out |
|---|---|---|---|---|
| cyber security roles / Board of directors and executive committee | Embedding cyber security; Championing a positive cyber security culture; Building cyber security expertise; Identifying critical business assets; Planning for major cyber security incidents | - | 1997 1998 1999 2000 2001 2002 2003 2004 2005 2006 | Inherited from the organisation (Q1); principles in 05 |
| cyber security roles / Chief information security officer | Providing cyber security leadership and guidance; Overseeing the cyber security program; Coordinating cyber security; Reporting on cyber security; Overseeing cyber security incident response activities; Contributing to business continuity and disaster recovery planning; Communicating a cyber security vision and strategy; Working with suppliers; Receiving and managing a dedicated cyber security budget; Overseeing cyber security personnel; Overseeing cyber security awareness training | - | 0714 1478 1617 1966 0724 0725 0726 0718 1918 0733 1618 0734 0720 0731 0732 0717 2020 0735 | Inherited from the organisation (Q1); principles in 05 |
| personnel security / Cyber security awareness training | Providing cyber security awareness training | 0252 1565 2022 | - |  |
| personnel security / Cyber security awareness training | Managing requests to modify user accounts; Synthetic impersonation; Posting work-related information on online services; Sending and receiving files via online services | - | 2071 2126 0820 2104 2105 2106 0824 | Personal conduct online: an organisation personnel policy |
| evaluated products / Evaluated product procurement | Evaluated product selection; Delivery of evaluated products | - | 0280 0285 0286* | Procurement of evaluated products: none used |
| evaluated products / Evaluated product usage | Using evaluated products | - | 0289 0290* | Procurement of evaluated products: none used |
| system hardening / Operating system hardening | Operating system selection; Operating system releases and versions; Hardening operating system configurations; Application management; Application control; Host-based intrusion detection and response solution; Software firewall; Device access control; Operating system event logging | - | 1743 1407 1408 1914 1409 1601 0383 0380 0341 1654 1655 1492 1745 2127 1896 2128 1584 1491 1592 0382 0843 1490 1656 1870 1871 1657 1658 0955 1471 1392 1746 1544 1659 1582 0846 1660 1341 1034 1416 1418 0343 0345 1976 1977 0582 | Deployment hardening of operating systems, server applications and isolation layers (Q4) |
| system hardening / User application hardening | User application selection; User application releases; Hardening user application configurations; Security products | - | 0938 1467 1915 2110 1806 1470 1235 2111 1825 | End-user application hardening: enterprise IT |
| system hardening / Server application hardening | Server application selection; Server application releases; Hardening server application configurations; Restricting privileges for server applications; Server application event logging | - | 1826 1483 1916 1246 1260 1247 2115 1245 1249 1250 1978 1979 | Deployment hardening of operating systems, server applications and isolation layers (Q4) |
| system hardening / Virtualisation hardening | Functional separation between operating environments | - | 1460 1604 1605 1606 1848 1607 1461* | Deployment hardening of operating systems, server applications and isolation layers (Q4) |
| system access / Identity and access management | System usage policy | 1864 | - |  |
| system access / Identity and access management | Unprivileged access to systems by foreign nationals; Privileged access to systems by foreign nationals; Control of Australian systems | - | 0409* 0411* 0446* 0447* 0078* 0854* | Above OFFICIAL: Sensitive |
| system access / Identity and access management | Emergency access to systems | - | 1610 1611 1612 1614 1615 1613 | Break-glass access: see 05, single-human continuity |
| system access / Identity and access management | Insecure authentication methods; Single-factor authentication; User account lockouts; Session locking; Screen locking; Session termination | - | 1603 1055 2076 2077 0417 1895 1403 0428 2012 0853 | Design-to control for a deployed system, not a development practice (Q2) |
| system access / Credential management | Password strength; Setting credentials for user accounts | - | 1559 0421 1558 2078 2079 2080 2081 1560* 1561* 1557* 0422* 1593 1227 1594 1595 1596 | Design-to control for a deployed system, not a development practice (Q2) |
| system access / Credential management | Changing credentials | 2144 | 1590 1955 1847 1956 | Enterprise identity administration (directory-specific, personnel or workstation controls) |
| system management / System administration | System administration processes and procedures | 0042 1211 | - |  |
| system management / System administration | Separate privileged operating environments; Administrative infrastructure; Administrative tools | - | 1898 1380 1687 1688 1689 1958 1385 1750 1386 1387 1899 2149 2150 | Enterprise administration infrastructure (privileged workstations, jump servers, remote-management tools) (Q4) |
| system management / Data backup and restoration | Digital preservation policy; Data backup and restoration processes and procedures; Performing and retaining backups; Testing restoration of backups | 1510 1547 1548 1511 1810 1811 1515 | - |  |
| system management / Data backup and restoration | Backup access | - | 1812 1813 1705 1706 | Account-level controls inside a backup system: operator or platform, once a backup exists (Q3) |
| system management / Data backup and restoration | Backup modification and deletion | 2151 | 1814 1707 1708 2152 | Account-level controls inside a backup system: operator or platform, once a backup exists (Q3) |
| security assurance / Security monitoring | Security monitoring policy; Centralised event logging facility; Event log details; Threat hunting; Event log retention | 0580 1405 1983 1984 1985 1815 0988 0585 1959 2153 1988 1989 | - |  |
| security assurance / Security monitoring | Event log monitoring | 0120 2116 2117 1986 1906 1907 1228 | 0109 1987 1960 1961 | Workstation, security-product and network-device logs: enterprise IT |
| networking / Network design and configuration | Network documentation; Network segmentation and segregation; Functional separation between networked devices and the internet; Functional separation between servers; Network encryption; Network access controls; Generating and issuing X.509 certificates for authentication; Using network-based intrusion detection and prevention systems; Encrypted Domain Name System Services; Protective Domain Name System Services | - | 0518 0516 1912 1178 1181 1577 2068 0385 1479 1781 0520 1182 1323 1324 1327 1028 1030 2017 1782 | Operator network; availability items are design-to (Q2, Q4) |
| networking / Service continuity for online services | Cloud-based hosting of online services; Capacity and availability planning and monitoring for online services; Using content delivery networks; Denial-of-service attack mitigation strategies | - | 1437 1579 1580 1581 1438 1439 1431 1436 1432 | Operator network; availability items are design-to (Q2, Q4) |
| cryptography / Internet Protocol Security | Mode of operation; Protocol selection; Key exchange; Encryption algorithms; Pseudorandom function; Integrity algorithms; Diffie-Hellman groups; Security association lifetimes; Perfect Forward Secrecy | - | 0494 0496 1233 1771 1772 0998 0999 0498 1000 | Network and server configuration, not code (Q4) |
| gateways / Web application firewalls | Using web application firewalls | - | 1862 | Operator gateway (web application firewall is design-to, Q2) |
| data transfers / Data transfers | Data transfer processes and procedures; Accountability for data transfers; Manual import of data; Manual export of data; Monitoring data import and export | - | 0663 1535* 0661 0657 1778 1187 1779 0669* 1586 1294 0660* | Manual data movement between systems; import of third-party code is covered by the software artefact controls |
| data transfers / Data transfers | Authorising export of data | - | 0664* 0675* 0665* | Above OFFICIAL: Sensitive |

## Candidate (a) controls I moved out

Topics the first pass put in scope where I excluded some or all controls, including the managed-service topics the owner placed outside the table (Q7). The other three managed-service topics (contracts and provider access) are wholly in the provisioned set.

| Guideline / Section / Topic | In | Out | Rationale for anything left out |
|---|---|---|---|
| cyber security roles / System owners / Protecting systems and their resources | 1633 1203 1634 0009 1635 1636 0027 1526 2021 | 1967* 1968* | Above OFFICIAL: Sensitive |
| procurement and outsourcing / Cyber supply chain risk management / Sourcing operating systems, applications, IT equipment, OT equipment and services | 1787 1788 | 1789 | Equipment, drivers, firmware or network devices: not software the team builds or depends on |
| procurement and outsourcing / Managed services and cloud services / Assessment of managed service providers | - | 1793 1971* | Provisioned by or inherited into the consuming project (Q7); 1971 above OFFICIAL: Sensitive |
| procurement and outsourcing / Managed services and cloud services / Outsourced cloud services | - | 1637 1638 1529* | Provisioned by or inherited into the consuming project (Q7); 1529 above OFFICIAL: Sensitive |
| procurement and outsourcing / Managed services and cloud services / Assessment of outsourced cloud service providers | - | 1570 1972* | Provisioned by or inherited into the consuming project (Q7); 1972 above OFFICIAL: Sensitive |
| system hardening / User application hardening / Artificial intelligence applications | 2112 2113 2114 | - | (2112 applies from OFFICIAL: Sensitive, Q5) |
| system access / Identity and access management / System access requirements | 0432 0434 0435 1865 | 0408 | Enterprise identity administration (directory-specific, personnel or workstation controls) |
| system access / Identity and access management / User identification | 0414 0415 | 1583 0420* | Enterprise identity administration (directory-specific, personnel or workstation controls) |
| system access / Identity and access management / Unprivileged access to systems | 1852 1566 | 0405 | Enterprise identity administration (directory-specific, personnel or workstation controls) |
| system access / Identity and access management / Privileged access to systems | 1507 1508 1175 1649 0445 1509 1650 | 1883 1263 | Enterprise identity administration (directory-specific, personnel or workstation controls) |
| system access / Identity and access management / Temporary access to systems | - | 0441 0443* | Enterprise identity administration (directory-specific, personnel or workstation controls) |
| system access / Identity and access management / Authenticating to systems | 1546 | 2136 | Design-to control for a deployed system, not a development practice (Q2) |
| system access / Identity and access management / Multi-factor authentication | 1679 1680 1173 0974 1505 1401 1872 1682 1894 2011 1920 1683 | 1504 1892 1893 1681 1919 1873 1874 | Design-to control for a deployed system, not a development practice (Q2) |
| system access / Identity and access management / Third-party application access and device code authentication | 2137 2138 2139 | 2140 | Device-code flow is an identity-provider setting |
| system access / Credential management / Setting credentials for built-in Administrator accounts, break glass accounts, local administrator accounts and service accounts | - | 1953 1685 1795 1954 1619 | Covered here by the application and workload credential controls (ISM-2141 to ISM-2146); Enterprise identity administration (directory-specific, personnel or workstation controls) |
| system access / Credential management / Revoking credentials | 2146 | 2145 | Covered here by the application and workload credential controls (ISM-2141 to ISM-2146) |
| system access / Credential management / Protecting credentials | 1402 1875 | 1597 1980 0418 1957 1861 1686 1897 1749 | Design-to control for a deployed system, not a development practice (Q2); Enterprise identity administration (directory-specific, personnel or workstation controls) |
| system access / Credential management / Protecting authentication artefacts | - | 2147 2148 | Design-to control for a deployed system, not a development practice (Q2) |
| system management / System maintenance / Mitigating known vulnerabilities | 1876 1690 1693 1877 1694 1695 1696 1902 | 1691 1692 1901 1878 1751 1879 1697 1903 1904 0300* | End-user applications (office suites, browsers, email, PDF): enterprise IT; Equipment, drivers, firmware or network devices: not software the team builds or depends on |
| system management / System maintenance / Cessation of support | 1905 0304 1501 1809 | 1704 1753 1981 1982 | End-user applications (office suites, browsers, email, PDF): enterprise IT; Equipment, drivers, firmware or network devices: not software the team builds or depends on |
| security assurance / Security assessments / Vulnerability scanning | 1807 1808 1698 1700 1701 1702 1921 | 1699 1752 1703 1900 | End-user applications (office suites, browsers, email, PDF): enterprise IT; Equipment, drivers, firmware or network devices: not software the team builds or depends on |
| database systems / Database servers / Functional separation between database servers and web servers | - | 1269 | Database server placement: operator infrastructure (Q4) |
| database systems / Database servers / Communications between database servers and web servers | - | 1277 | Database server placement: operator infrastructure (Q4) |
| database systems / Database servers / Network environment | - | 1270 1271 1272 | Database server placement: operator infrastructure (Q4) |
| database systems / Database servers / Segregation of development, testing, staging and production database servers | - | 1273 | Database server placement: operator infrastructure (Q4) |
| cryptography / Cryptographic fundamentals / Communications security doctrine | - | 0499* | Above OFFICIAL: Sensitive |
| cryptography / Cryptographic fundamentals / High Assurance Cryptographic Equipment | - | 1802* | Above OFFICIAL: Sensitive |
| cryptography / Cryptographic fundamentals / Cryptographic implementation assurance | 0457 0465 | 0460* 0467* | Above OFFICIAL: Sensitive (0457 and 0465 apply from OFFICIAL: Sensitive, Q5) |
| cryptography / Cryptographic fundamentals / Data recovery | - | 0455 | Cryptographic equipment, media or email handling |
| cryptography / Cryptographic fundamentals / Handling encrypted IT equipment and media | - | 0462 | Cryptographic equipment, media or email handling |
| cryptography / Cryptographic fundamentals / Transporting cryptographic equipment | - | 0501 | Cryptographic equipment, media or email handling |
| cryptography / Cryptographic algorithms / Using Diffie-Hellman | 0472 1629 | 1759* | Above OFFICIAL: Sensitive |
| cryptography / Cryptographic algorithms / Using Elliptic Curve Diffie-Hellman | 0474 | 1761* 1762* | Above OFFICIAL: Sensitive |
| cryptography / Cryptographic algorithms / Using the Elliptic Curve Digital Signature Algorithm | 0475 | 1763* 1764* | Above OFFICIAL: Sensitive |
| cryptography / Cryptographic algorithms / Using Rivest-Shamir-Adleman | 0476 0477 | 1765* | Above OFFICIAL: Sensitive |
| cryptography / Cryptographic algorithms / Using Secure Hashing Algorithms | 1766 | 1767* 1768* | Above OFFICIAL: Sensitive |
| cryptography / Cryptographic algorithms / Using symmetric cryptographic algorithms | 1769 0479 | 1770* | Above OFFICIAL: Sensitive |
| cryptography / Secure Shell / Configuring Secure Shell | - | 1506 0484 | Network and server configuration, not code (Q4) |
| cryptography / Secure Shell / Authentication mechanisms | - | 0485 1449 | Network and server configuration, not code (Q4) |
| cryptography / Secure Shell / Automated remote access | - | 0487 0488 | Network and server configuration, not code (Q4) |
| cryptography / Secure Shell / SSH-agent | - | 0489 | Network and server configuration, not code (Q4) |

## Every section, with counts

| Guideline | Section | Controls | In table | Provisioned or inherited by the project | Out: above OFFICIAL: Sensitive | Out: other | Why out |
|---|---|---|---|---|---|---|---|
| cyber security roles | Board of directors and executive committee | 10 | 0 | 0 | 0 | 10 | Inherited from the organisation (Q1) (10) |
| cyber security roles | Chief information security officer | 18 | 0 | 0 | 0 | 18 | Inherited from the organisation (Q1) (18) |
| cyber security roles | System owners | 14 | 12 | 0 | 2 | 0 |  |
| cyber security incidents | Managing cyber security incidents | 10 | 10 | 0 | 0 | 0 |  |
| cyber security incidents | Responding to cyber security incidents | 11 | 11 | 0 | 0 | 0 |  |
| procurement and outsourcing | Cyber supply chain risk management | 15 | 14 | 0 | 0 | 1 | Equipment, drivers, firmware or network devices: not software the team builds or depends on (1) |
| procurement and outsourcing | Managed services and cloud services | 25 | 0 | 22 | 3 | 0 | Provisioned by or inherited into the consuming project (Q7) (22) |
| cyber security documentation | Development and maintenance of cyber security documentation | 5 | 5 | 0 | 0 | 0 |  |
| cyber security documentation | System-specific cyber security documentation | 6 | 6 | 0 | 0 | 0 |  |
| physical security | Facilities and systems | 18 | 0 | 0 | 8 | 10 | No software-team artefact: physical, equipment, media, cabling, telephony, email or mobility infrastructure (7); Inherited from the organisation; applies from OFFICIAL: Sensitive (3) |
| physical security | IT equipment and media | 1 | 0 | 0 | 0 | 1 | No software-team artefact: physical, equipment, media, cabling, telephony, email or mobility infrastructure (1) |
| personnel security | Cyber security awareness training | 17 | 4 | 0 | 0 | 13 | Personal conduct online: an organisation personnel policy (13) |
| communications infrastructure | Cabling infrastructure | 47 | 0 | 0 | 22 | 25 | No software-team artefact: physical, equipment, media, cabling, telephony, email or mobility infrastructure (25) |
| communications infrastructure | Emanation security | 6 | 0 | 0 | 4 | 2 | No software-team artefact: physical, equipment, media, cabling, telephony, email or mobility infrastructure (1); Inherited from the organisation; applies from OFFICIAL: Sensitive (1) |
| communications systems | Telephone systems | 9 | 0 | 0 | 0 | 9 | No software-team artefact: physical, equipment, media, cabling, telephony, email or mobility infrastructure (9) |
| communications systems | Video conferencing and Internet Protocol telephony | 16 | 0 | 0 | 1 | 15 | No software-team artefact: physical, equipment, media, cabling, telephony, email or mobility infrastructure (15) |
| communications systems | Multifunction devices | 7 | 0 | 0 | 0 | 7 | No software-team artefact: physical, equipment, media, cabling, telephony, email or mobility infrastructure (7) |
| communications systems | Fax machines and services | 1 | 0 | 0 | 0 | 1 | No software-team artefact: physical, equipment, media, cabling, telephony, email or mobility infrastructure (1) |
| enterprise mobility | Enterprise mobility | 8 | 0 | 0 | 1 | 7 | No software-team artefact: physical, equipment, media, cabling, telephony, email or mobility infrastructure (3); Inherited from the organisation; applies from OFFICIAL: Sensitive (4) |
| enterprise mobility | Mobile device management | 17 | 0 | 0 | 2 | 15 | No software-team artefact: physical, equipment, media, cabling, telephony, email or mobility infrastructure (14); Inherited from the organisation; applies from OFFICIAL: Sensitive (1) |
| enterprise mobility | Mobile device usage | 26 | 0 | 0 | 3 | 23 | No software-team artefact: physical, equipment, media, cabling, telephony, email or mobility infrastructure (23) |
| evaluated products | Evaluated product procurement | 3 | 0 | 0 | 1 | 2 | Procurement of evaluated products: none used (2) |
| evaluated products | Evaluated product usage | 2 | 0 | 0 | 1 | 1 | Procurement of evaluated products: none used (1) |
| information technology equipment | IT equipment usage | 9 | 0 | 0 | 1 | 8 | No software-team artefact: physical, equipment, media, cabling, telephony, email or mobility infrastructure (8) |
| information technology equipment | IT equipment maintenance or repairs | 6 | 0 | 0 | 1 | 5 | No software-team artefact: physical, equipment, media, cabling, telephony, email or mobility infrastructure (5) |
| information technology equipment | IT equipment sanitisation and destruction | 16 | 0 | 0 | 3 | 13 | No software-team artefact: physical, equipment, media, cabling, telephony, email or mobility infrastructure (13) |
| information technology equipment | IT equipment disposal | 4 | 0 | 0 | 1 | 3 | No software-team artefact: physical, equipment, media, cabling, telephony, email or mobility infrastructure (3) |
| media | Media usage | 16 | 0 | 0 | 0 | 16 | No software-team artefact: physical, equipment, media, cabling, telephony, email or mobility infrastructure (16) |
| media | Media sanitisation | 14 | 0 | 0 | 5 | 9 | No software-team artefact: physical, equipment, media, cabling, telephony, email or mobility infrastructure (9) |
| media | Media destruction | 23 | 0 | 0 | 2 | 21 | No software-team artefact: physical, equipment, media, cabling, telephony, email or mobility infrastructure (19); Inherited from the organisation; applies from OFFICIAL: Sensitive (2) |
| media | Media disposal | 3 | 0 | 0 | 0 | 3 | No software-team artefact: physical, equipment, media, cabling, telephony, email or mobility infrastructure (3) |
| system hardening | Operating system hardening | 55 | 0 | 0 | 0 | 55 | Deployment hardening of operating systems, server applications and isolation layers (Q4) (45); Enterprise platform hardening (directory services, workstation tooling) (10) |
| system hardening | User application hardening | 37 | 3 | 0 | 0 | 34 | End-user application hardening: enterprise IT (34) |
| system hardening | Server application hardening | 62 | 0 | 0 | 0 | 62 | Enterprise platform hardening (directory services, workstation tooling) (50); Deployment hardening of operating systems, server applications and isolation layers (Q4) (12) |
| system hardening | Virtualisation hardening | 7 | 0 | 0 | 1 | 6 | Deployment hardening of operating systems, server applications and isolation layers (Q4) (6) |
| system access | Identity and access management | 80 | 41 | 0 | 8 | 31 | Design-to control for a deployed system, not a development practice (Q2) (18); Enterprise identity administration (directory-specific, personnel or workstation controls) (6); Break-glass access: see 05, single-human continuity (6); Device-code flow is an identity-provider setting (1) |
| system access | Credential management | 43 | 7 | 0 | 4 | 32 | Design-to control for a deployed system, not a development practice (Q2) (16); Enterprise identity administration (directory-specific, personnel or workstation controls) (12); Covered here by the application and workload credential controls (ISM-2141 to ISM-2146) (4) |
| system management | System administration | 17 | 4 | 0 | 0 | 13 | Enterprise administration infrastructure (privileged workstations, jump servers, remote-management tools) (Q4) (13) |
| system management | System maintenance | 28 | 14 | 0 | 1 | 13 | Equipment, drivers, firmware or network devices: not software the team builds or depends on (9); End-user applications (office suites, browsers, email, PDF): enterprise IT (4) |
| system management | Data backup and restoration | 16 | 8 | 0 | 0 | 8 | Account-level controls inside a backup system: operator or platform, once a backup exists (Q3) (8) |
| security assurance | Security monitoring | 23 | 19 | 0 | 0 | 4 | Workstation, security-product and network-device logs: enterprise IT (4) |
| security assurance | Security assessments | 13 | 9 | 0 | 0 | 4 | Equipment, drivers, firmware or network devices: not software the team builds or depends on (3); End-user applications (office suites, browsers, email, PDF): enterprise IT (1) |
| software development | Software development fundamentals | 81 | 81 | 0 | 0 | 0 |  |
| software development | Artificial intelligence application development | 19 | 19 | 0 | 0 | 0 |  |
| software development | Mobile application development | 1 | 1 | 0 | 0 | 0 |  |
| software development | Web application development | 13 | 13 | 0 | 0 | 0 |  |
| database systems | Database servers | 6 | 0 | 0 | 0 | 6 | Database server placement: operator infrastructure (Q4) (6) |
| database systems | Databases | 7 | 7 | 0 | 0 | 0 |  |
| email | Email usage | 9 | 0 | 0 | 1 | 8 | No software-team artefact: physical, equipment, media, cabling, telephony, email or mobility infrastructure (8) |
| email | Email gateways and servers | 17 | 0 | 0 | 0 | 17 | No software-team artefact: physical, equipment, media, cabling, telephony, email or mobility infrastructure (17) |
| networking | Network design and configuration | 48 | 0 | 0 | 0 | 48 | Enterprise network infrastructure (29); Operator network; availability items are design-to (Q2, Q4) (19) |
| networking | Wired networks | 5 | 0 | 0 | 0 | 5 | Enterprise network infrastructure (5) |
| networking | Wireless networks | 16 | 0 | 0 | 1 | 15 | Enterprise network infrastructure (15) |
| networking | Service continuity for online services | 9 | 0 | 0 | 0 | 9 | Operator network; availability items are design-to (Q2, Q4) (9) |
| cryptography | Cryptographic fundamentals | 12 | 5 | 0 | 4 | 3 | Cryptographic equipment, media or email handling (3) |
| cryptography | Cryptographic algorithms | 31 | 22 | 0 | 9 | 0 |  |
| cryptography | Cryptographic protocols | 2 | 2 | 0 | 0 | 0 |  |
| cryptography | Internet Protocol Security | 9 | 0 | 0 | 0 | 9 | Network and server configuration, not code (Q4) (9) |
| cryptography | Secure Shell | 7 | 0 | 0 | 0 | 7 | Network and server configuration, not code (Q4) (7) |
| cryptography | Secure/Multipurpose Internet Mail Extensions | 1 | 0 | 0 | 0 | 1 | Cryptographic equipment, media or email handling (1) |
| cryptography | Transport Layer Security | 9 | 9 | 0 | 0 | 0 |  |
| gateways | Gateways | 21 | 0 | 0 | 3 | 18 | Gateway infrastructure (18) |
| gateways | Cross domain solutions | 8 | 0 | 0 | 8 | 0 |  |
| gateways | Firewalls | 2 | 0 | 0 | 0 | 2 | Gateway infrastructure (2) |
| gateways | Web application firewalls | 1 | 0 | 0 | 0 | 1 | Operator gateway (web application firewall is design-to, Q2) (1) |
| gateways | Diodes | 4 | 0 | 0 | 2 | 2 | Gateway infrastructure (2) |
| gateways | Web proxies | 2 | 0 | 0 | 0 | 2 | Gateway infrastructure (2) |
| gateways | Web content filters | 7 | 0 | 0 | 0 | 7 | Gateway infrastructure (7) |
| gateways | Content filtering | 15 | 0 | 0 | 1 | 14 | Gateway infrastructure (14) |
| gateways | Peripheral switches | 3 | 0 | 0 | 2 | 1 | Gateway infrastructure (1) |
| data transfers | Data transfers | 14 | 0 | 0 | 6 | 8 | Manual data movement between systems; import of third-party code is covered by the software artefact controls (8) |
| **Total** | | **1143** | **326** | **22** | **112** | **683** | |

## Scope questions and the owner's answers

Each question is a scope call. The owner's recorded decision follows, quoted where the owner's words were given, then its effect on the audit.

**Q1. Do the board and CISO controls (28) apply, with the owner standing in for both?**
Decision: leave them out, for this reason: "The single human owner is really the operator-developer in charge of using The Forge to create the software. That single human owner works within a larger organisation that must have the CISO et al controls implemented. So it would be more precise to say that the product of using The Forge only satisfies the ISM if it is able to inherit all those controls from its organisation. This should be documented explicitly."
Effect: the 28 controls are out as 'Inherited from the organisation', listed with the rest of that dependency in the section of that name above, and the single-human framing is the operator-developer, not the organisation.

**Q2. Should 'design-to' product controls be rated?** (password and lockout, session locking, customer MFA, web application firewalls, availability and denial-of-service planning; about 45)
Decision: out of the table; the Forge should carry a product security baseline.
Effect: R2 keeps the baseline and makes it selectable by the recorded target (R21).

**Q3. Are monitoring, logging and backup in scope?**
Decision: they stay in scope.
Effect: 27 controls in, 12 account-level or device-log controls out.

**Q4. Is deployment hardening in scope?** (operating system, server application and virtualisation hardening, database server placement, network segmentation, IPsec and SSH, administrative infrastructure; about 120)
Decision: out; the Forge supplies a hardening checklist for projects.
Effect: R2 names the checklist explicitly.

**Q5. Which target should the ratings be read against?**
Decision: development activities using the Forge will often be up to and including OFFICIAL: Sensitive; the software created could be used at any classification; the project owner needs an opportunity to decide the target classification for the system being created.
Effect: assumption 1 sets the target. The development environment and process are rated against non-classified through OFFICIAL: Sensitive; three OS-only controls join the table (ISM-2112, 0457, 0465); 11 OS-only organisation controls join the inherited list; the out category becomes 'above OFFICIAL: Sensitive' (112). The CSV gains a 'Classification applicability' column. New R21: the Forge prompts the project owner to decide and record the target classification and maturity level at stage 0, confirmed at stage 3, and product controls are then selected by it.

**Q6. Keep the 36 cryptographic algorithm and TLS parameter controls as separate rows?**
Decision: keep them separate.
Effect: the 36 rows stay separate. Two further cryptography rows, ISM-0457 and 0465, sit beside them from Q5.

**Q7. Are the managed-service and cloud-service controls (22) rightly in, treating the model provider, agent harness and code host as managed services?**
Decision: no. "the project that consumes the forge will decide for themselves where to host the git repo, GitHub or GitLab, the agent LLMs, the agent harness, and the development environments. The Forge can be clear that these are not controlled by or supplied by The Forge, and will need to be provisioned within or inherited by the project."
Effect: the 22 controls leave the table for the section 'Provisioned by or inherited into the consuming project' above, with their IDs; R14 asks the Forge to state this boundary in its template docs.

**Q8. Should the operational incident-handling controls stay in?**
Decision: they stay. The owner added that the product of using the Forge is not only architecture and threat-model documentation with the code; it must also include incident response plans, risk management plans, risk matrices and the like.
Effect: R22 lists the deliverables beyond code, and `00-executive-summary.md` and `04-fundamental-shortfalls.md` state them.

**Q9. Is it right to apply the AI application controls to the Forge's own agent team?**
Decision: yes, but many are to be inherited (for example the harness's auto-approve behaviour), while the Forge's own human-gating rules (for example owner approval of SDLC statement wording) count as Forge-implemented.
Effect: 18 AI rows carry a responsibility split between inherited and Forge-implemented, citing `.forge/process-and-evidence.md`'s gating rules (ISM-2113 in particular). Six rows that are wholly a harness or provider setting move from Not implemented to Not evidenced (inherited): ISM-2092, 2093, 2157, 2159, 2103, 2123.

**Q10. Do the three awareness-training controls apply to the supervising human?**
Decision: keep them, rated against the consuming project's owner: the project owner who uses the Forge is responsible for completing them; the Forge itself will not assess the competency of the supervising human.
Effect: ISM-0252, 1565 and 2022 are rated against the project owner (still Not implemented, since nothing records them), and R20 proposes no Forge assessment of the human. The competency of the models is a separate evidence item (`06-restricted-access-and-competency.md`).
