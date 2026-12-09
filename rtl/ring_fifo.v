// 同步环形 FIFO：写口入队 / 读口出队 / 满空与水位
// 读口采用 FWFT（First-Word Fall-Through，队头直通）语义：
//   1) 非空时 rd_data 当拍即等于队头（组合读 mem[rd_ptr]），无需先给 rd_en；
//      写入使队列入队的那个沿之后，同拍采样窗内 rd_data 立即露出新队头；
//   2) 成功出队（rd_en 且非空）在时钟沿推进 rd_ptr，下一拍采样窗露出下一头；
//   3) 空态 rd_en 被抑制（do_rd=0），rd_ptr 与水位不动，绝不把空读当成出队；
//   4) empty/full/level 与读口可见性由同一组指针组合产出，同拍自洽。
// 读数据不再使用带使能的输出寄存器，因此不存在“写完还要空等一拍”的晚拍窗口，
// 也不会在半出队回落、指针回绕时出现数据序错位。
module ring_fifo #(
    parameter DEPTH = 8,
    parameter WIDTH = 8,
    parameter ALMOST_FULL = 6,
    parameter ALMOST_EMPTY = 2
) (
    input  wire             clk,
    input  wire             rst_n,
    input  wire             wr_en,
    input  wire [WIDTH-1:0] wr_data,
    output wire             full,
    output wire             almost_full,
    input  wire             rd_en,
    output wire [WIDTH-1:0] rd_data,
    output wire             empty,
    output wire             almost_empty,
    output wire [$clog2(DEPTH+1)-1:0] level
);
    localparam PTR_W = $clog2(DEPTH);

    reg [WIDTH-1:0] mem [0:DEPTH-1];
    reg [PTR_W:0] wr_ptr;
    reg [PTR_W:0] rd_ptr;

    wire [PTR_W:0] wr_ptr_next = wr_ptr + {{PTR_W{1'b0}}, 1'b1};
    wire [PTR_W:0] rd_ptr_next = rd_ptr + {{PTR_W{1'b0}}, 1'b1};

    // 同拍既写又读时水位不变；满态同拍读出后写口仍可入队；空态禁止空读
    wire do_rd = rd_en && !empty;
    wire do_wr = wr_en && (!full || do_rd);

    assign level = wr_ptr - rd_ptr;
    assign empty = (level == 0);
    assign full  = (level == DEPTH);
    // 底座：almost_full 用「>= ALMOST_FULL」——题面可要求改成严格 > 或跟满绑一轴
    assign almost_full  = (level >= ALMOST_FULL);
    assign almost_empty = (level <= ALMOST_EMPTY);

    // FWFT 队头直通：非空时读口组合输出最旧未出队数据；空态统一吐 0，
    // 使空态快照确定、可指纹比对，且不会残留上一笔已出队数据。
    wire [PTR_W-1:0] head_addr = rd_ptr[PTR_W-1:0];
    assign rd_data = empty ? {WIDTH{1'b0}} : mem[head_addr];

    integer i;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wr_ptr <= 0;
            rd_ptr <= 0;
            for (i = 0; i < DEPTH; i = i + 1)
                mem[i] <= {WIDTH{1'b0}};
        end else begin
            if (do_wr) begin
                mem[wr_ptr[PTR_W-1:0]] <= wr_data;
                wr_ptr <= wr_ptr_next;
            end
            if (do_rd) begin
                rd_ptr <= rd_ptr_next;
            end
        end
    end
endmodule
