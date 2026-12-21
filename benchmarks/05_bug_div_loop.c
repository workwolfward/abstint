// 第 4 轮循环 i = 3，10 / (i - 3) 除以 0（n >= 4 即可到达）。
int main(int n) {
  int i;
  i = 0;
  while (i < n) {
    10 / (i - 3);    //@ expect: bug
    i = i + 1;
  }
  return 0;
}
