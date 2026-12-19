# NightCap

> ### NightCap is a tool for constructing custom electrophysiology implants for performing multi-site electrophysiology. Given a set of stereotaxic coordinates for up to 16 brain regions, this pipeline will produce a 3D-printable implant along with a custom electrode interface board (EIB) where holes in both are stereotaxically defined.

#### *Created by: [Yosif (Joe) Zaki, PhD](https://github.com/joezaki) and [Graham Milford](https://github.com/GrahamM11) in [André Fenton's laboratory](https://github.com/FentonLab) at NYU*
#### *Note: NightCap was made initially for performing long-term electrophysiology for sleep studies; however, this tool can be applied as readily to any chronic electrophysiology setup.*
***

## *Procedure*
### *General Overview*

> 1.  First, create a CSV file of stereotaxic locations with the following columns: `['Region', 'AP', 'ML', 'DV', 'Type']`.
> 1. `Type` should be one of `['LFP', 'GND', 'REF', 'EEG', 'EMG']`.
> 1. Save this file to the `StereotaxCoords` folder.
> 1. Proceed to **_Implant_** instructions below to construct the 3D-printable implant.
> 1. Proceed to **_PCB_**, **_Bottom PCB_**, and **_Top PCB_** instructions to construct the bottom and top PCBs.
> 1. Proceed to **_Manufacturing PCBs_** instructions to submit the PCB order.
> 1. Proceed to **_Assembly_** to put everything together.<br>
> *Note: Images below are examples from running the pipeline on the CSV provided in the repo: `./StereotaxCoords/CTX_TH_HPC_Bilateral_16Ch.csv`*

***

### *Implant*
> 1. We will be using OpenSCAD to construct the 3d-printable STL files. [Install OpenSCAD here.](https://openscad.org) *Note that you may first have to allow your computer to trust the program before you can open it.*
> 1. In the **_Implant_** sub-folder, open the `generate_implant.py` file in a text editor. In the `Specify parameters` section, update `brain_regions_csv` with the filename of your stereotaxic coordinates file. Modify any other parameters of interest here.
> 1. Open a terminal window, navigate to where you cloned the **_NightCap_** folder: `cd ~/path/to/NightCap`
> 1. Create the conda environment: `conda env create -f environment.yml`<br>*Note: If you do not have conda installed on your computer, [install Anaconda here](https://anaconda.org) first.*
> 1. Activate environment: `source activate nightcap`
> 1. Execute script: `python generate_implant.py`. It may take a few minutes to run. The terminal window will print statements as the pipeline progresses.
> 1. A folder called `./GeneratedFiles/Implant` should have been created. Check inside this folder for a folder with the current time.
> 1. Send the files `implant.stl` and `depth_guide.stl` to be 3d-printed, preferably using a high-resolution resin printer (e.g., FormLabs Form4).

*Inside this folder should be the following files:*

| File/Folder                                       | Description |
| -----------                                       | ----------- |
| `implant.stl` & `depth_guide.stl`          | 3D-printable STL files |
| `implant.scad` & `depth_guide.scad` | SCAD files for constructing STL files |
| `regions.csv` | original stereotaxic coordinates CSV |
| `implant_depth_guide.html`  | interactive visualization of the stl files for the implant and depth guide |
| `2d_implant.html` & `3d_implant.html`  | interactive visualizations of the implant mapping |
| `3d_implant_animation.gif` | GIF of the 3D rotating implant for presentations (optional) |

<div align="center">
    <img src="./images/implant/implant_depth_guide.svg" alt="implant_depth_guide" width="700" /><br>
    <img src="./images/implant/2d_implant.svg" alt="2d_implant" width="700" /><br>
    <img src="./images/implant/3d_implant.svg" alt="3d_implant" width="700" /><br>
    <img src="./images/implant/3d_implant_animation.gif" alt="3d_implant_animation" width="700" />
</div>

***

### *PCB*
> - **Only perform the following two steps prior to first use of this pipeline:**
> 1. For PCB construction, we will use the KiCad software. [Install KiCad here.](https://kicad.org)
> 1. After installing KiCad, install the Freerouting plugin:
> > - Open KiCad
> > - `Tools -> Plugin and Content Manager`
> > - Find "Freerouting" and install.
> > - Click "Apply Pending Changes"
> > - [Install Java here.](https://adoptium.net/temurin/releases)
> > - After installation, restart KiCad.

***

### *Bottom PCB*
> 1. In the **_BottomPCB_** subfolder, open `generate_bottom_pcb.py` file in a text editor. In the `Specify parameters` section, update `brain_regions_csv` with the filename of your stereotaxic coordinates file. Modify any other parameters of interest here.
> 1. In KiCad, open project by clicking on `.../NightCap/PCB/BottomPCB/BottomPCB.kicad_pro`
> 1. Click on PCB Editor. A blank window should pop up.
> 1. `Tools -> Scripting Console`
> 1. Execute script: `exec(open('./generate_bottom_pcb.py').read())`
> 1. A folder should have been created in `./GeneratedFiles/BottomPCB/` with the current time.
> 1. Navigate below to the **_Manufacturing PCBs_** section for instructions on submitting the PCB order.

*Inside this folder should be the following files:*

| File/Folder                                | Description |
| -----------                                | ----------- |
| `NightCap_BottomPCB_JLCPCB_Production.zip` | main file to upload to JLCPCB for PCB construction |
| `NightCap_BottomPCB_Gerbers/`              | folder with gerber files for PCB construction |
| `channel_map.csv`                          | mapping between each brain region and the EIB channel |
| `autoroute.ses`                            | file with autorouting track data |
| `figures/`                                 | folder with visualizations of PCB |

<div align="center">
    <img src="./images/bottom_pcb/BottomPCB-top_view.svg" alt="bottom_pcb_top_view" width="350" />
    <img src="./images/bottom_pcb/BottomPCB-bottom_view.svg" alt="bottom_pcb_bottom_view" width="350" />
</div>

***

### *Top PCB*
> 1. In the **_TopPCB_** subfolder, open `generate_top_pcb.py` file in a text editor. In the `Specify parameters` section, update `which_connector` to be one of `['molex', 'omnetics']`. Modify any other parameters of interest here.
> 1. In KiCad, open project by clicking on `.../NightCap/PCB/TopPCB/TopPCB.kicad_pro`
> 1. Click on PCB Editor. A blank window should pop up.
> 1. `Tools -> Scripting Console`
> 1. Execute script: `exec(open('./generate_top_pcb.py').read())`
> 1. A folder should have been created in `./GeneratedFiles/TopPCB/` with the current time.
> 1. Navigate below to the **_Manufacturing PCBs_** section for instructions on submitting the PCB order.

*Inside this folder should be the following files:*

| File/Folder                             | Description |
| -----------                             | ----------- |
| `NightCap_TopPCB_JLCPCB_Production.zip` | main file to upload to JLCPCB for PCB construction |
| `NightCap_TopPCB_Gerbers/`              | folder with gerber files for PCB construction |
| `NightCap_TopPCB_BOM.csv`               | file for bill of materials for connector (molex or omnetics) |
| `NightCap_TopPCB_positions.csv`         | file placement position for connector onto PCB |
| `autoroute.ses`                         | file with autorouting track data |
| `figures/`                              | folder with visualizations of PCB |

<div align="center">
    <img src="./images/top_pcb/TopPCB-top_view.svg" alt="top_pcb_top_view" width="350" />
    <img src="./images/top_pcb/TopPCB-bottom_view.svg" alt="top_pcb_bottom_view" width="350" />
</div>

***

### *Manufacturing PCBs*
> - Once the BottomPCB and TopPCB files have been made, these files need to be submitted to a PCB manufacturer for construction. 
> - We have been using [JLCPCB](https://jlcpcb.com/) so these instructions are assuming you will be using JLCPCB.
> - For these instructions, we will be using the folders that have been generated in `./GeneratedFiles/BottomPCB` and `./GeneratedFiles/TopPCB`.
> 1. For the BottomPCB, upload the `NightCap_BottomPCB_JLCPCB_Production.zip` folder to JLCPCB.
> 1. After uploading, most of the defaults will suffice. Importantly, ensure the PCB thickness is 0.8mm and that the surface finish is ENIG 1U" gold.
> 1. Specify the PCB quantity and click **SAVE TO CART**.
> 1. For the BottomPCB, upload the `NightCap_TopPCB_JLCPCB_Production.zip` folder to JLCPCB.
> 1. After uploading, make the same changes to the defaults as above (PCB thickness is 0.8mm, surface finish is ENIG 1U" gold).
> 1. Toggle **PCB Assembly** to on; specify the PCB quantity and click **NEXT**.
> 1. You will be brought to a page where you will need to upload the `NightCap_TopPCB_BOM.csv` and `NightCap_TopPCB_positions.csv` for attaching the connector. Upload and click **Process BOM & CPL**.
> 1. Identify the connector and click **NEXT**.
> 1. Connector should be automatically attached to the right place. Confirm that that is the case and click **NEXT**. On the next page click **SAVE TO CART**.
> 1. Finally, place order.

***

### *Assembly*
> - Once implant, depth guide, TopPCB, and BottomPCB have been created, the whole implant needs to be assembled.
> - Consult the [Parts List](PartsList.md) for any additional parts you may need for assembly.
> - First, construct a tester TopPCB, by soldering gold pins into all the outer holes of the TopPCB. The gold pins should be facing down to mate with header pins on the BottomPCB.
> 1. First, take wire of your choosing for LFP, EEG, EMG, GND, and REF.
> 1. Cut each wire to ~20mm long using sharp scissors, and strip 1mm of insulation off one end of each wire. This side will connect to the BottomPCB.
> 1. Feed header pins into each outer via on the BottomPCB and solder into place, with the long part of the header pin facing up to mate with the TopPCB.
> 1. Attach implant onto BottomPCB.
> 1. Secure depth guide onto the implant.
> 1. Feed each wire through the holes in the BottomPCB. They should feed cleanly through the BottomPCB, implant, and depth guide. Solder them in place.
> 1. Connect the BottomPCB with the tester TopPCB that was previously assembled. This will allow you to temporarily mate the two PCBs for impedance testing in the next step.
> 1. At this point, the impedance of each electrode is tested by submerging the signal and ground wires into saline and running a program to test impedances.
> 1. If the impedances in the previous test are appropriate, snip the wires to length at the point at which they exit the depth guide, using sharp scissors. If not, de-solder and re-solder the same or new wires and repeat the impedance test.
> 1. Remove the depth guide.
> 1. Remove the tester TopPCB and now attach an empty TopPCB through the header pins on the BottomPCB. Solder the TopPCB to the BottomPCB by connecting all the outer holes.
> 1. Optionally, glue magnets to bottom of BottomPCB if using the [Neuralynx QuickClip adapter](https://neuralynx.fh-co.com/research-hardware/animal-interfaces/adapters/adpt-eib-16-qc-hs-16/) for easier connecting between EIB & headstage.
> 1. The NightCap is now ready for implantation. Finally, the NightCap is surgically implanted into the subject for recording.

### Happy recording! :sparkles: