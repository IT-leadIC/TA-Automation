"""Starter VLSI vocabulary. Synced idempotently: missing entries are added, nothing is
removed or renamed, so additions made by LeadIC staff in the app are kept.

LeadIC's recruiters should review this list (docs/05 Phase 3); it is a starting point,
not an authoritative taxonomy.
"""

from __future__ import annotations

# (code, name, [(subcode, subname), ...])
DOMAINS: list[tuple[str, str, list[tuple[str, str]]]] = [
    ("architecture", "SoC / IP Architecture", [
        ("micro-architecture", "Micro-architecture"), ("performance-modelling", "Performance modelling"),
    ]),
    ("rtl-design", "RTL Design", [
        ("ip-design", "IP design"), ("soc-integration", "SoC integration"), ("low-power-design", "Low-power design"),
        ("lint-cdc-rdc", "Lint / CDC / RDC"),
    ]),
    ("design-verification", "Design Verification", [
        ("ip-verification", "IP verification"), ("soc-verification", "SoC verification"),
        ("formal-verification", "Formal verification"), ("gate-level-simulation", "Gate-level simulation"),
        ("verification-ip", "Verification IP (VIP)"),
    ]),
    ("dft", "Design for Test (DFT)", [
        ("scan-atpg", "Scan & ATPG"), ("mbist", "Memory BIST"), ("jtag-boundary-scan", "JTAG / boundary scan"),
        ("dft-verification", "DFT verification / pattern simulation"),
    ]),
    ("synthesis", "Logic Synthesis", [
        ("logic-synthesis", "Logic synthesis"), ("logic-equivalence", "Logic equivalence checking"),
    ]),
    ("physical-design", "Physical Design", [
        ("floorplanning", "Floorplanning & power planning"), ("place-route", "Place & route / CTS"),
        ("sta", "Static timing analysis (STA)"), ("physical-verification", "Physical verification (DRC/LVS)"),
        ("ir-em", "IR drop / EM analysis"), ("signoff", "Signoff & tapeout"),
    ]),
    ("analog-mixed-signal", "Analog & Mixed-Signal", [
        ("analog-design", "Analog circuit design"), ("ams-verification", "AMS verification"),
        ("rf-design", "RF design"), ("serdes-pll", "SerDes / PLL / data converters"),
    ]),
    ("custom-layout", "Layout", [
        ("analog-layout", "Analog layout"), ("custom-digital-layout", "Custom digital layout"),
        ("memory-layout", "Memory layout"), ("std-cell-layout", "Standard-cell layout"),
    ]),
    ("memory-design", "Memory Design", [
        ("sram-design", "SRAM / memory compiler design"), ("memory-characterization", "Characterisation"),
    ]),
    ("fpga", "FPGA & Prototyping", [
        ("fpga-design", "FPGA design"), ("fpga-prototyping", "FPGA prototyping"), ("emulation", "Emulation"),
    ]),
    ("post-silicon", "Post-silicon Validation", [
        ("silicon-validation", "Silicon validation / bring-up"), ("ate-test", "ATE / product test"),
    ]),
    ("embedded", "Embedded & Firmware", [
        ("firmware", "Firmware / BSP"), ("device-drivers", "Device drivers"),
    ]),
]

# (name, category, vendor, aliases)
SKILLS: list[tuple[str, str, str | None, list[str]]] = [
    # Languages
    ("Verilog", "language", None, ["verilog hdl"]),
    ("SystemVerilog", "language", None, ["system verilog", "sv"]),
    ("VHDL", "language", None, []),
    ("SystemC", "language", None, []),
    ("C", "language", None, []),
    ("C++", "language", None, ["cpp"]),
    ("Python", "language", None, []),
    ("Perl", "language", None, []),
    ("Tcl", "language", None, ["tcl/tk"]),
    ("Shell scripting", "language", None, ["bash", "csh", "shell"]),
    ("SKILL", "language", "Cadence", ["cadence skill"]),
    # Methodologies
    ("UVM", "methodology", None, ["universal verification methodology"]),
    ("SystemVerilog Assertions", "methodology", None, ["sva", "assertions"]),
    ("Functional coverage", "methodology", None, ["coverage driven verification", "cdv"]),
    ("Formal verification", "methodology", None, ["formal", "fpv"]),
    ("Low power (UPF/CPF)", "methodology", None, ["upf", "cpf", "low power"]),
    ("Clock domain crossing (CDC)", "methodology", None, ["cdc"]),
    ("Reset domain crossing (RDC)", "methodology", None, ["rdc"]),
    ("Scan insertion", "methodology", None, ["scan"]),
    ("ATPG", "methodology", None, []),
    ("MBIST", "methodology", None, ["memory bist"]),
    ("Static timing analysis", "methodology", None, ["sta", "timing closure"]),
    ("Clock tree synthesis", "methodology", None, ["cts"]),
    ("Physical verification (DRC/LVS)", "methodology", None, ["drc", "lvs", "pv"]),
    ("IR drop / EM analysis", "methodology", None, ["ir drop", "em analysis", "ir/em"]),
    ("Gate-level simulation", "methodology", None, ["gls"]),
    ("Logic equivalence checking", "methodology", None, ["lec", "equivalence checking"]),
    # Protocols / standards
    ("AMBA AXI", "protocol", None, ["axi", "axi4"]),
    ("AMBA AHB", "protocol", None, ["ahb"]),
    ("AMBA APB", "protocol", None, ["apb"]),
    ("AMBA CHI", "protocol", None, ["chi"]),
    ("PCIe", "protocol", None, ["pci express"]),
    ("USB", "protocol", None, []),
    ("DDR / LPDDR", "protocol", None, ["ddr", "lpddr", "ddr4", "ddr5"]),
    ("Ethernet", "protocol", None, []),
    ("MIPI", "protocol", None, ["mipi csi", "mipi dsi"]),
    ("I2C", "protocol", None, []),
    ("SPI", "protocol", None, []),
    ("UART", "protocol", None, []),
    ("CXL", "protocol", None, []),
    ("JTAG", "protocol", None, ["ieee 1149.1"]),
    # Synopsys tools
    ("VCS", "tool", "Synopsys", []),
    ("Verdi", "tool", "Synopsys", []),
    ("Design Compiler", "tool", "Synopsys", ["dc", "dc shell"]),
    ("Fusion Compiler", "tool", "Synopsys", ["fc"]),
    ("IC Compiler II", "tool", "Synopsys", ["icc2", "icc"]),
    ("PrimeTime", "tool", "Synopsys", ["pt", "primetime si"]),
    ("Formality", "tool", "Synopsys", []),
    ("SpyGlass", "tool", "Synopsys", []),
    ("TestMAX / TetraMAX", "tool", "Synopsys", ["tetramax", "testmax"]),
    ("StarRC", "tool", "Synopsys", []),
    ("IC Validator", "tool", "Synopsys", ["icv"]),
    ("HSPICE", "tool", "Synopsys", []),
    ("Custom Compiler", "tool", "Synopsys", []),
    # Cadence tools
    ("Xcelium", "tool", "Cadence", ["incisive", "irun"]),
    ("Genus", "tool", "Cadence", []),
    ("Innovus", "tool", "Cadence", ["encounter"]),
    ("Tempus", "tool", "Cadence", []),
    ("Conformal", "tool", "Cadence", ["conformal lec"]),
    ("JasperGold", "tool", "Cadence", ["jasper"]),
    ("Virtuoso", "tool", "Cadence", []),
    ("Spectre", "tool", "Cadence", []),
    ("Modus", "tool", "Cadence", []),
    ("Quantus", "tool", "Cadence", []),
    ("Pegasus", "tool", "Cadence", []),
    ("Voltus", "tool", "Cadence", []),
    # Siemens EDA tools
    ("Questa", "tool", "Siemens EDA", ["questasim", "modelsim"]),
    ("Calibre", "tool", "Siemens EDA", []),
    ("Tessent", "tool", "Siemens EDA", []),
    ("Veloce", "tool", "Siemens EDA", []),
    # Others
    ("RedHawk", "tool", "Ansys", ["redhawk-sc"]),
    ("Vivado", "tool", "AMD", []),
    ("Quartus", "tool", "Intel", []),
    ("Palladium", "tool", "Cadence", []),
    ("ZeBu", "tool", "Synopsys", []),
]
