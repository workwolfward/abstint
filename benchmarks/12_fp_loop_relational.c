// 循环不变量 i + k == 10：i < k 蕴含 i <= 4，但区间域看不到 i 与 k 的关系。
int main() {
  int a[10];
  int i;
  int k;
  i = 0;
  k = 10;
  while (i < k) {
    a[i] = 0;        //@ expect: safe
    i = i + 1;
    k = k - 1;
  }
  return 0;
}
