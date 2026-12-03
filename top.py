import csv
import os
import random
import time
File_Name = "memory.csv"
CACHE_FILE = "cache.csv" 
eviction_log = []
powder = -1

"""  
I = 0b00 | Control = 1 (this means we are writing) | 00 = write req
S = 0b01 | Control = 0 (this means we are reading) | 01 = Upgrade
E = 0b10                                           | 10  = PutM
M = 0b11                                           | 11 = read req

"""
STATE_MAP = {"I": 0b00, "S": 0b01, "E": 0b10, "M": 0b11}  # only used to read old csv files


def load_ram_csv():
    ram = {}
    with open(File_Name, mode="r") as file:
        reader = csv.DictReader(file)

        for row in reader:
            addr = int(row["Address"], 2)
            val = int(row["Data"], 16)
            ram[addr] = val

    return ram

def save_ram_csv(ram):
    with open(File_Name, mode="w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["Address", "Data"])

        for addr, val in ram.items():
            addr_str = f"0b{addr:06b}"
            val_str = f"0x{val:08X}"

            writer.writerow([addr_str, val_str])
Ram = load_ram_csv()
def load_cache_csv(cache):
    global powder

    if not os.path.exists(CACHE_FILE):
        return cache.cache_dict

    with open(CACHE_FILE, mode="r") as file:
        reader = csv.DictReader(file)

        for row in reader:

            if not row.get("Slot") or not row["Slot"].isdigit():
                break

            slot = int(row["Slot"])
            block = cache.cache_dict[slot]

            if row["Address"] != "None" and row["Address"] != "":
                block.address = int(row["Address"], 2)
            else:
                block.address = None

            if row["Data"] != "None" and row["Data"] != "":
                block.data = int(row["Data"], 16)
            else:
                block.data = 0

            s = row["State"]
            block.state = STATE_MAP[s] if s in STATE_MAP else int(s)
            block.order = int(row["Order"])
            if (block.order > powder) :
                powder = block.order


    powder = powder + 1 


    return cache.cache_dict

def save_cache_csv(cache_dict):

    with open(CACHE_FILE, mode="w", newline="") as file:
        writer = csv.writer(file)

        writer.writerow(["Slot", "Address", "Data", "State", "Order"])

        for slot, block in cache_dict.items():

            addr_str = (
                f"0b{block.address:06b}"
                if isinstance(block.address, int)
                else "None"
            )

            data_str = (
                f"0x{block.data:08X}"
                if isinstance(block.data, int)
                else "None"
            )

            writer.writerow([
                slot,
                addr_str,
                data_str,
                block.state,
                block.order
            ])

        for _ in range(3):
            writer.writerow([])

        writer.writerow(["--- Eviction Summary (Stack View) ---"])
        writer.writerow(["Event", "Address", "Data"])

        for event_row in reversed(eviction_log):
            writer.writerow(event_row)

def log_cache_event(address, data, state):

    event = None

    if state == 0b11:
        event = "Write Back"

    elif state == 0b10:
        event = "Silent Eviction"

    if event:
        eviction_log.append([
            event,
            f"0b{address:06b}",
            f"0x{data:08X}"
        ])


class Hub: 

    def __init__(self):
        self.request_buffer =None 
        self.return_block = None
        self.caches = []          # index in this list == cache_id (register in order 0, 1, ...)
        self.busy = 0             # HUB BUSY: 1 as soon as the hub holds a request
        self.priority = 0         # PRIORITY BIT: id of the cache that wins the next collision
        self.control = None
        self.address = None
        self.data = None
        self.requester_id = None

    def register(self,cache):
        self.caches.append(cache)
        cache.hub = self 

    def recieve_request(self,control,address,data,requester):
        self.control = control 
        self.address = address
        self.data = data
        self.requester_id = requester   # cache_id of whoever sent the request
        self.busy = 1                   # hub has a request -> HUB BUSY on

    def arbitrate(self, requesting_ids):
        # only called with the caches that raised a request in the SAME step
        if len(requesting_ids) == 0:
            return None
        if len(requesting_ids) == 1:
            return requesting_ids[0]   # no collision: first come first serve, priority bit untouched

        # real collision (2+ requests at the same moment)
        winner = self.priority
        self.priority = 1 - winner   # loser gets priority next time
        print(f"request collision, cache {winner} wins, priority bit now points to cache {self.priority}")
        return winner

    def snoop_others(self, requester, control):
        # hub makes HT = 1 first, then checks GC, then snoops
        result = (0b00, 0) # [1]here is the data from the hub
        for c in self.caches:
            if c is requester:
                continue
            c.ht = 1
            if c.gc == 1:
                # golden case in flight, hub waits, HT stays 1
                print(f"cache {c.cache_id} is in a golden case, hub waits (HT stays 1)")
                return None
            resp = c.snoop_by_hub(control, self.address)
            # the hub will wait from the snooped cache then only will change ht = 0
            c.ht = 0   # snoop and state change finished
            if resp[0] != 0b00:
                result = resp
        return result

    def process_request(self):
        # returns 1 when the request is finished, 0 when the hub is still waiting
        # find the cache whose id matches, not whatever sits at that list position
        requester = next(c for c in self.caches if c.cache_id == self.requester_id)
        #requester is our cache

        if (self.control == 0b10):
            print("this is a PutM request")
            Ram[self.address] =  self.data
            print(" the data has been installed in the Ram")

        elif(self.control == 0b00 or self.control == 0b01):
            if self.control == 0b00:
                print("this is a write request")
            else:
                print("this is an upgrade request")
            snoop = self.snoop_others(requester, 0b1)
            if snoop is None:
                return 0
            # a line is one 32-bit word and the core overwrites all of it,
            # so even if the other cache was in M its data is not needed
            requester.reply_htc(0b11, self.data)

        elif(self.control == 0b11):
            print("this is a read request")
            snoop = self.snoop_others(requester, 0b0)
            if snoop is None:
                return 0
            self.cache_response, self.response_data = snoop
            if (self.cache_response == 0b00):
                print("nobody has it, interacting with the ram")
                requester.reply_htc(0b10, Ram.get(self.address, 0))   # E
            else :
                if self.cache_response == 0b10:
                    print("other cache was in M, installing its data in the ram")
                    Ram[self.address] = self.response_data
                requester.reply_htc(0b01, self.response_data)          # S

        self.busy = 0
        return 1

                
 

class Cache_Block:

    def __init__(self):
        self.address = None
        self.order = 0
        self.state = 0b00
        self.data = 0

    def show(self):
        print(f"Address : {self.address}")
        print(f"Data    : {self.data}")
        print(f"State   : {self.state}")
        print(f"Order   : {self.order}")


#writeback method is missing
class Core :
    def __init__(self, core_id):
        self.core_id = core_id
        self.request = None
        self.write_data = None
        self.return_read_data = None  #what will we get on the CCD line
        self.return_write_validation = None  #what will we get on the ccd line
        self.permission = 1 # permission will be given if the data has been received through the ccd line (data of the previous request)
        self.flag = None # this flag will check what to expect in axi stream return. Expect data or expect write validation
        
    def generate_request(self):
        if(self.permission):
             
            self.request = random.randint(0, 0b1111111)
            #1 bits of what to do (1 = write, 0 = read)
            #6 bits of the address
            return self.request

    def generate_write_data(self):
        if(self.permission):
            self.write_data = random.randint(0, 0xffffffff)
            return self.write_data
 
    def process_request(self):
        time.sleep(3)
        
        print("The core Has a new Request \n we are now about to process a new request")
        print("  ")
        print(" ")
        request_address = self.request & (0b0111111)
        print(f"this is the requested address bin({request_address:06b})")
        request_control = self.request >> 6
        print(f"{request_control:01b} these are the control bits")

        self.return_read_data = None          # clear the previous reply
        self.return_write_validation = None

        if  request_control:
            self.flag = 0 # expect write validation
            print(f"this is the Write Request and the data to be written is \n hex {self.write_data:08x}")
        else:
            self.flag = 1 #expect read validation
            print(" this is a read request") 
        print(" the request will now go out of core to the Cache")
        self.permission = 0
        print(" ")

    def cache_to_core(self): #update the name of cachetocore to ccd

        if self.flag == 0:

            if self.return_write_validation is None:
                print("Core is waiting for write validation")

            elif self.return_write_validation == 1:
                print("Core: Write transaction completed successfully")
                self.permission = 1 

            

        else :

            if self.return_read_data is None:
                print("Core is waiting for read data")
               
                

            else:
                print(f"Core has received the data: {self.return_read_data}, End the transaction")
                self.permission = 1
   


class Cache:

    def __init__(self, cache_id):
        self.cache_id = cache_id
        self.hub = None
        self.core = None
        self.request = None
        self.write_data = None
        self.slot = None
       

        self.flag = 0b0 # 1 bit #1 means cache is expecting a reply , 0 means cache is expecting a snoop
        self.state = 0b0 # 8 bits
    
        self.ht = 0b0 #1 means hub is waiting
        self.gc = 0b0 #golden case

        self.cache_dict = {
            i: Cache_Block() for i in range(4)
        } # 4 cache blocks being instansiated

    def recieve_request(self,request,write_data): #CCR (ReqFromCore)
        time.sleep(3)
        print(" the cache has recieved the request")
        self.request = request 
        self.write_data = write_data

    def find_cache_slot(self, addr):#finding for a hit
        for slot, block in self.cache_dict.items():
            if block.address == addr and block.state != 0b00:
                return slot
        return None

    def get_slot_for_miss(self): #this is for finding the empty block (from the 4 blocks) so we can process a miss request
        for slot, block in self.cache_dict.items():
            if block.state == 0b00 or block.address is None: 
                return slot # block found 

        return self.min() # block not found , evict something

    def Write_Cache(self, slot, Write_Data): #write hit (E or M)
        
        self.cache_dict[slot].data = Write_Data
        self.cache_dict[slot].state = 0b11
        print("This is a write cache hit")
        return 1  #write validation sent to the core
        

    def Read_Cache(self, slot): #read hit
        
        Read_Data = self.cache_dict[slot].data
        print("This is a read cache hit")
      
        return Read_Data

    def min(self):
        min = 100000
        for slot in self.cache_dict.keys():
            if self.cache_dict[slot].order<min:
                min = self.cache_dict[slot].order
                slt = slot

        
        Eviction_Data = self.cache_dict[slt].data
        Eviction_Address = self.cache_dict[slt].address
        return slt

    def write_back(self,data,address,event): # AXI REQ
        if event == 0b11:   # only an M block needs a PutM
            print(f"we are giving hub the block so it will write back")
            self.hub.recieve_request(0b10,address,data,self.cache_id) # our PutM request
            self.hub.process_request()
            print("eviction done")
        else:
            print("this block is clean, silent eviction")
        log_cache_event(address,data,event)

    
    def Cache_Write_Miss(self, Address, Write_Data):
    
            Cache = self.cache_dict
    
            print("this is a write cache miss")
    
            self.slot = self.get_slot_for_miss()
            if Cache[self.slot].state != 0b00:
                self.write_back(Cache[self.slot].data, Cache[self.slot].address, Cache[self.slot].state)
                Cache[self.slot].state = 0b00   # victim is gone

            # now that we have space we will give hub our Write request, means we will ask hub to find the block for us 

            self.hub.recieve_request(0b00,Address,Write_Data,self.cache_id)
            return self.hub.process_request()

    def Cache_Read_Miss(self, Address):

            Cache = self.cache_dict

            print("this is a read cache miss")

            self.slot = self.get_slot_for_miss()
            if Cache[self.slot].state != 0b00:
                self.write_back(Cache[self.slot].data, Cache[self.slot].address, Cache[self.slot].state)
                Cache[self.slot].state = 0b00   # victim is gone

            self.hub.recieve_request(0b11,Address,None,self.cache_id)
            return self.hub.process_request()

    def Cache_Upgrade(self, hit_slot, Address, Write_Data): # write hit on an S block

            print("this is a write hit on an S block, we need an upgrade")

            self.slot = hit_slot
            self.hub.recieve_request(0b01,Address,Write_Data,self.cache_id)
            return self.hub.process_request()


    def check_golden_case(self,request):
        Control = self.request >> 6
        Address = self.request & 0b0111111
        self.gc = 0
        for slot , block in self.cache_dict.items():
            if(block.address != Address):
                continue
            if(Control) :
                # write: golden only if we already own the line (E or M)
                if(block.state == 0b10 or block.state == 0b11):
                    print("this is a golden case")
                    self.gc = 1
            else :
                # read: golden if the line is valid (S, E or M)
                if(block.state != 0b00) :
                    print("this is a golden case")
                    self.gc = 1

        
    def snoop_by_hub(self, control, address):
        # 1. search the cache for a valid copy
        slot = self.find_cache_slot(address)

        # 2. nothing matched -> miss response
        if slot is None:
            print("no block found")
            return 0b00, 0

        found = self.cache_dict[slot]

        # 3. block found, respond based on request type
        if control:  # other cache wants to write
            print("The required block by the hub is in the cache, invalidating it")
            found.state = 0b00
            return 0b11, found.data

        # other cache wants to read
        if found.state == 0b11:
            print("found a modified block, hub will write it to the memory")
            found.state = 0b01
            return 0b10, found.data
        else:
            print("found a SE block")
            found.state = 0b01
            return 0b01, found.data

  
    def process_request(self, core):
        # returns 1 = finished, 0 = hub is still working on it, -1 = held in the request buffer (HT = 1)

        global powder

        self.core = core

        # 1. Get request information
        Control = self.request >> 6
        Address = self.request & 0b0111111

        if (self.ht == 1) :
            print("the hub is snooping us, request stays in the request buffer")
            return -1

        print(f"Cache is processing address: {Address:06b}") #next optimisation would be to complete the whole request rather than just making gc =1 
        self.check_golden_case(self.request)

        # 2. Check whether address exists in cache
        hit_slot = self.find_cache_slot(Address)

        # 3. Process cache hit
        if hit_slot is not None:

            print("CACHE HIT")

            if Control == 0:
                # Read request
                core.return_read_data = self.Read_Cache(hit_slot)

            elif self.cache_dict[hit_slot].state == 0b01:
                # Write request on an S block, needs the hub
                return self.Cache_Upgrade(hit_slot, Address, self.write_data)

            else:
                # Write request on E or M
                core.return_write_validation = self.Write_Cache(
                    hit_slot, self.write_data
                )

            self.gc = 0   # core got its reply
            return 1

        # 4. Process cache miss
        else:
            if Control == 1:
                return self.Cache_Write_Miss(Address, self.write_data)
            else:
                return self.Cache_Read_Miss(Address)

           
    def reply_htc(self,control,final_data): # reply from hub to the cache
        # control = the state the hub grants us: 0b11 (M) write, 0b10 (E) or 0b01 (S) read
        global powder

        block = self.cache_dict[self.slot]
        address = self.request & 0b0111111

        new_line = (block.state == 0b00 or block.address != address)

        block.address = address
        block.state = control

        if control == 0b11:
            block.data = self.write_data
            self.core.return_write_validation = 1
        else:
            block.data = final_data
            self.core.return_read_data = final_data

        if new_line:   # FIFO order is set only when a line is installed
            block.order = powder
            powder = powder + 1

        self.gc = 0   # core got its reply





# pre execution phase




c0 = Core(0)
hub = Hub()
cache0 = Cache(0)
cache1 = Cache(1)
hub.register(cache0)
hub.register(cache1)
load_cache_csv(cache0)
print(" before execution is is how the cache looks like \n")
print("")

for k, v in cache0.cache_dict.items():

        addr_str = f"{v.address:06b}" if isinstance(v.address, int) else "None"
        data_str = f"0x{v.data:08X}" if isinstance(v.data, int) else "None"

        print(f"Slot {k}: Address={addr_str}, Data={data_str}, State={v.state}, Order={v.order}")


# EXECUTION phase
for i in range(3):
    Request = c0.generate_request()
    Write_Data = c0.generate_write_data()
    c0.process_request()



    cache0.recieve_request(Request,Write_Data)
    print("Request:", cache0.request)

    if cache0.process_request(c0) != 1 :
        print("the request did not finish yet")


   
    c0.cache_to_core()




# post execution phase
    for k, v in cache0.cache_dict.items():

        addr_str = f"{v.address:06b}" if isinstance(v.address, int) else "None"
        data_str = f"0x{v.data:08X}" if isinstance(v.data, int) else "None"

        print(f"Slot {k}: Address={addr_str}, Data={data_str}, State={v.state}, Order={v.order}")


    time.sleep(3)

    print("Now we will save the cache into cache.csv file")
    print(" ")
    print(" ")

    time.sleep(1)

    save_cache_csv(cache0.cache_dict)



save_ram_csv(Ram)
save_cache_csv(cache0.cache_dict)
